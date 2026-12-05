import logging
import subprocess
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
from zipfile import ZipFile

logger = logging.getLogger(__name__)


class DockerError(Exception):
    pass


def docker(*args: str, timeout: int = 30) -> str:
    command = args[0]
    try:
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, errors="replace",
            check=True, timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise DockerError("Docker CLI is unavailable on the backend host.") from exc
    except subprocess.TimeoutExpired as exc:
        raise DockerError(f"Docker {command} timed out.") from exc
    except subprocess.CalledProcessError as exc:
        logger.error("Docker %s failed: %s", command, exc.stderr.strip())
        raise DockerError(f"Docker {command} failed. Check the backend logs.") from exc
    except OSError as exc:
        raise DockerError(f"Could not start Docker {command}.") from exc
    return result.stdout.strip()


@contextmanager
def run_service(name: str, archive: Path):
    container = f"idp-{name}-{uuid4().hex}"
    image = f"{container}:latest"
    run_attempted = False
    try:
        with TemporaryDirectory() as directory, ZipFile(archive) as scaffold:
            context = Path(directory)
            for filename in ("Dockerfile", "requirements.txt", "main.py"):
                (context / filename).write_bytes(scaffold.read(f"{name}/{filename}"))
            docker("build", "--tag", image, str(context), timeout=600)

        run_attempted = True
        container_id = docker(
            "run", "--detach", "--name", container,
            "--publish", "127.0.0.1::8000", image,
        )
        address = docker("port", container, "8000/tcp")
        host, _, port = address.partition(":")
        if host != "127.0.0.1" or not port.isascii() or not port.isdecimal():
            raise DockerError("Docker did not publish a localhost port for the service.")
        wait_for_health(int(port))
        yield {
            "container_id": container_id,
            "container_name": container,
            "image": image,
            "health_url": f"http://{address}/health",
        }
    except Exception:
        if run_attempted:
            remove("rm", "--force", container)
        remove("image", "rm", image)
        raise


def wait_for_health(port: int) -> None:
    deadline = monotonic() + 20
    while monotonic() < deadline:
        connection = HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("GET", "/health")
            if connection.getresponse().status == 200:
                return
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        sleep(0.25)
    raise DockerError("The container did not respond to /health in time.")


def remove(*args: str) -> None:
    try:
        docker(*args)
    except DockerError:
        logger.warning("Docker cleanup could not complete for %s", args[-1])
