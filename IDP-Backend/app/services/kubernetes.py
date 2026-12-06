import logging
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from app.services.generator import create_deployment_yaml

logger = logging.getLogger(__name__)


class WorkloadError(Exception):
    pass


def run_command(*argv: str, timeout: int = 30) -> None:
    command = next(arg for arg in argv[1:] if not arg.startswith("-"))
    operation = f"{argv[0]} {command}"
    try:
        subprocess.run(
            argv, capture_output=True, text=True, errors="replace",
            check=True, timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise WorkloadError(f"{argv[0]} is unavailable on the backend host.") from exc
    except subprocess.TimeoutExpired as exc:
        raise WorkloadError(f"{operation} timed out.") from exc
    except subprocess.CalledProcessError as exc:
        logger.error("%s failed: %s", operation, (exc.stderr or exc.stdout or "").strip())
        raise WorkloadError(f"{operation} failed. Check the backend logs.") from exc
    except OSError as exc:
        raise WorkloadError(f"Could not start {operation}.") from exc


@contextmanager
def deploy_service(name: str, archive: Path, cluster: str):
    workload_id = uuid4().hex
    namespace = f"idp-{workload_id}"
    image = f"{name}:idp-{workload_id}"
    context = f"kind-{cluster}"
    kubectl = ("kubectl", f"--context={context}")
    scoped = (*kubectl, f"--namespace={namespace}")
    namespace_attempted = False
    build_attempted = False

    try:
        run_command(*kubectl, "get", "--raw=/readyz")
        with TemporaryDirectory() as directory, ZipFile(archive) as scaffold:
            staging = Path(directory)
            build_context = staging / "build"
            build_context.mkdir()
            for filename in ("Dockerfile", "requirements.txt", "main.py"):
                (build_context / filename).write_bytes(scaffold.read(f"{name}/{filename}"))
            create_deployment_yaml(staging, name, image)
            service_manifest = staging / "service.yaml"
            service_manifest.write_bytes(scaffold.read(f"{name}/service.yaml"))

            build_attempted = True
            run_command("docker", "build", "--tag", image, str(build_context), timeout=600)
            run_command("kind", "load", "docker-image", image, f"--name={cluster}", timeout=180)
            namespace_attempted = True
            run_command(*kubectl, "create", "namespace", namespace)
            run_command(
                *scoped, "apply", "-f", str(staging / "deployment.yaml"), "-f", str(service_manifest),
            )
        run_command(*scoped, "rollout", "status", f"deployment/{name}", "--timeout=120s", timeout=130)
        yield {
            "context": context,
            "namespace": namespace,
            "deployment_name": name,
            "service_name": name,
            "image": image,
        }
    except Exception:
        if namespace_attempted:
            cleanup(*kubectl, "delete", "namespace", namespace, "--ignore-not-found", "--wait=false")
        if build_attempted:
            cleanup("docker", "image", "rm", image)
        raise


def cleanup(*argv: str) -> None:
    try:
        run_command(*argv)
    except WorkloadError:
        logger.warning("Cleanup failed: %s", " ".join(argv))
