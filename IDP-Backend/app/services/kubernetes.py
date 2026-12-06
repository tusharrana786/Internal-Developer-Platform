import json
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


def run_command(*argv: str, timeout: int = 30) -> str:
    command = next(arg for arg in argv[1:] if not arg.startswith("-"))
    operation = f"{argv[0]} {command}"
    try:
        result = subprocess.run(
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
    return result.stdout or ""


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


def workload_status(context: str, namespace: str, name: str) -> tuple[str, str | None]:
    try:
        output = run_command(
            "kubectl", f"--context={context}", f"--namespace={namespace}",
            "get", "deployments,pods", "-o", "json", "--request-timeout=5s", timeout=8,
        )
        resources = json.loads(output)["items"]
    except (WorkloadError, ValueError, KeyError):
        return "Unknown", "Could not read Kubernetes state."

    deployment = next(
        (item for item in resources
         if item["kind"] == "Deployment" and item["metadata"]["name"] == name),
        None,
    )
    if deployment is None:
        return "Unknown", "Deployment is missing from the cluster."

    waiting_reasons = []
    for pod in resources:
        metadata = pod["metadata"]
        if (pod["kind"] != "Pod" or metadata.get("deletionTimestamp")
                or metadata.get("labels", {}).get("app") != name):
            continue
        for container in pod.get("status", {}).get("containerStatuses", []):
            reason = container.get("state", {}).get("waiting", {}).get("reason")
            if reason == "CrashLoopBackOff":
                return reason, "A container is repeatedly exiting."
            if reason:
                waiting_reasons.append(reason)

    status = deployment.get("status", {})
    desired = deployment["spec"].get("replicas", 1)
    if desired == 0:
        return "Pending", "Deployment is scaled to zero."
    if (status.get("observedGeneration", 0) >= deployment["metadata"]["generation"]
            and status.get("updatedReplicas", 0) == desired
            and status.get("replicas", 0) == desired
            and status.get("availableReplicas", 0) >= desired):
        return "Running", None
    return "Pending", next(iter(waiting_reasons), "Waiting for the Deployment to become available.")


def cleanup(*argv: str) -> None:
    try:
        run_command(*argv)
    except WorkloadError:
        logger.warning("Cleanup failed: %s", " ".join(argv))
