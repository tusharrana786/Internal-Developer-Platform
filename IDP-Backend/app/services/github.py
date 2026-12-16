import json
import logging
import os
import subprocess
from base64 import b64encode
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

logger = logging.getLogger(__name__)
WORKFLOW_TEMPLATE = Path(__file__).with_name("deploy.workflow.yml")


class RepositoryError(Exception):
    pass


class RepositoryExistsError(RepositoryError):
    pass


class GitHubProvisioner:
    def __init__(self, organization: str, token: str):
        self.organization = organization
        self.token = token

    def request(self, method: str, path: str, body: dict | None = None) -> None:
        request = Request(
            f"https://api.github.com/{path}",
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "internal-developer-platform",
            },
        )
        try:
            with urlopen(request, timeout=15):
                pass
        except HTTPError as exc:
            if method == "POST" and exc.code == 422:
                try:
                    errors = json.load(exc).get("errors", [])
                except ValueError:
                    errors = []
                if any(
                    isinstance(error, dict) and error.get("field") == "name"
                    and "already exists" in error.get("message", "").lower()
                    for error in errors
                ):
                    raise RepositoryExistsError("A GitHub repository with that name already exists.") from None
            raise RepositoryError(f"GitHub rejected the repository request (HTTP {exc.code}).") from None
        except (URLError, OSError):
            raise RepositoryError("Could not reach GitHub to provision the repository.") from None

    @contextmanager
    def provision(self, name: str, archive: Path, cluster: str, workload: dict):
        url = f"https://github.com/{self.organization}/{name}"
        with TemporaryDirectory() as directory, ZipFile(archive) as scaffold:
            staging = Path(directory)
            for filename in ("Dockerfile", "requirements.txt", "main.py"):
                (staging / filename).write_bytes(scaffold.read(f"{name}/{filename}"))
            write_workflow(staging, cluster, workload)

            run_git(staging, "init", "--initial-branch=main")
            run_git(staging, "add", "--", ".")
            run_git(
                staging, "-c", "user.name=Internal Developer Platform",
                "-c", "user.email=idp@users.noreply.github.com",
                "-c", "commit.gpgSign=false", "commit", "-m", "Scaffold service and deployment workflow",
            )
            self.request("POST", f"orgs/{self.organization}/repos", {"name": name, "private": True})
            try:
                authorization = b64encode(f"x-access-token:{self.token}".encode()).decode()
                run_git(staging, "push", f"{url}.git", "main:main", authorization=authorization)
                yield url
            except Exception:
                try:
                    self.request("DELETE", f"repos/{self.organization}/{name}")
                except RepositoryError:
                    logger.error("Could not clean up newly created repository %s", url)
                    raise RepositoryError(f"Provisioning failed. Remove the incomplete repository at {url} before retrying.") from None
                raise


def write_workflow(directory: Path, cluster: str, workload: dict) -> None:
    template = WORKFLOW_TEMPLATE.read_text(encoding="utf-8")
    for key, value in {
        "KIND_CLUSTER": cluster,
        "KUBE_CONTEXT": workload["context"],
        "KUBE_NAMESPACE": workload["namespace"],
        "DEPLOYMENT_NAME": workload["deployment_name"],
    }.items():
        template = template.replace(f"__{key}__", json.dumps(value))
    workflow = directory / ".github" / "workflows" / "deploy.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(template, encoding="utf-8")


def run_git(directory: Path, *args: str, authorization: str | None = None) -> None:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if authorization is not None:
        env.update({
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {authorization}",
        })
    try:
        subprocess.run(
            ("git", "-c", "http.followRedirects=false", *args),
            cwd=directory, env=env, capture_output=True, check=True, timeout=60,
        )
    except (subprocess.SubprocessError, OSError):
        raise RepositoryError("Git could not prepare or push the scaffold to GitHub.") from None
