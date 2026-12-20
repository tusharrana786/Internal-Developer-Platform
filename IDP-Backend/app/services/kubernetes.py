import logging
import subprocess
from base64 import b64encode
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

import yaml
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from urllib3.exceptions import HTTPError

logger = logging.getLogger(__name__)
KUBERNETES_ERRORS = (ApiException, ConfigException, HTTPError, OSError)
WRITE_TIMEOUT = 30
READ_TIMEOUT = 5
LOG_TAIL_LINES = 200
LOG_LIMIT_BYTES = 65536
ENVIRONMENT_SECRET = "idp-environment"
SERVICE_DOMAIN = "myplatform.local"
INGRESS_CLASS = "traefik"


class WorkloadError(Exception):
    pass


class DeploymentNotFoundError(WorkloadError):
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
def deploy_service(name: str, archive: Path, cluster: str, team_namespace=None):
    workload_id = uuid4().hex
    namespace = team_namespace or f"idp-{workload_id}"
    image = f"{name}:idp-{workload_id}"
    context = f"kind-{cluster}"
    try:
        api_client = config.new_client_from_config(context=context, persist_config=False)
    except KUBERNETES_ERRORS as exc:
        logger.warning("Could not load Kubernetes context %s: %s", context, exc)
        raise WorkloadError(f"Could not load Kubernetes context {context}.") from exc

    with api_client:
        with provision_workload(api_client, archive, name, cluster, namespace, image, shared=bool(team_namespace)):
            yield {
                "context": context,
                "namespace": namespace,
                "deployment_name": name,
                "service_name": name,
                "url": None if team_namespace else f"http://{name}.{SERVICE_DOMAIN}",
                "image": image,
            }


@contextmanager
def provision_workload(api_client, archive: Path, name: str, cluster: str, namespace: str, image: str, *, shared=False):
    core = client.CoreV1Api(api_client)
    apps = client.AppsV1Api(api_client)
    created = []
    namespace_attempted = False
    build_attempted = False

    try:
        core.get_api_resources(_request_timeout=READ_TIMEOUT)
        with TemporaryDirectory() as directory, ZipFile(archive) as scaffold:
            staging = Path(directory)
            build_context = staging / "build"
            build_context.mkdir()
            for filename in ("Dockerfile", "requirements.txt", "main.py"):
                (build_context / filename).write_bytes(scaffold.read(f"{name}/{filename}"))
            deployment = yaml.safe_load(scaffold.read(f"{name}/deployment.yaml"))
            deployment["spec"]["template"]["spec"]["containers"][0]["image"] = image
            service = yaml.safe_load(scaffold.read(f"{name}/service.yaml"))

            build_attempted = True
            run_command("docker", "build", "--tag", image, str(build_context), timeout=600)
            run_command("kind", "load", "docker-image", image, f"--name={cluster}", timeout=180)
            if shared:
                pod = deployment["spec"]["template"]["spec"]
                pod.update(serviceAccountName="workload", automountServiceAccountToken=False)
                pod["securityContext"] = {"runAsNonRoot": True, "runAsUser": 10001,
                                          "seccompProfile": {"type": "RuntimeDefault"}}
                pod["containers"][0]["securityContext"] = {
                    "allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]},
                }
            else:
                core.create_namespace(
                    client.V1Namespace(metadata=client.V1ObjectMeta(name=namespace)),
                    _request_timeout=WRITE_TIMEOUT,
                )
                namespace_attempted = True
            apps.create_namespaced_deployment(namespace, deployment, _request_timeout=WRITE_TIMEOUT)
            created.append(apps.delete_namespaced_deployment)
            if f"{name}/hpa.yaml" in scaffold.namelist():
                client.AutoscalingV2Api(api_client).create_namespaced_horizontal_pod_autoscaler(
                    namespace, yaml.safe_load(scaffold.read(f"{name}/hpa.yaml")), _request_timeout=WRITE_TIMEOUT,
                )
                created.append(client.AutoscalingV2Api(api_client).delete_namespaced_horizontal_pod_autoscaler)
            core.create_namespaced_service(namespace, service, _request_timeout=WRITE_TIMEOUT)
            created.append(core.delete_namespaced_service)
            if not shared:
                client.NetworkingV1Api(api_client).create_namespaced_ingress(
                    namespace,
                    {
                        "metadata": {"name": name},
                        "spec": {
                            "ingressClassName": INGRESS_CLASS,
                            "rules": [{
                                "host": f"{name}.{SERVICE_DOMAIN}",
                                "http": {"paths": [{
                                    "path": "/",
                                    "pathType": "Prefix",
                                    "backend": {"service": {
                                        "name": name,
                                        "port": {"number": service["spec"]["ports"][0]["port"]},
                                    }},
                                }]},
                            }],
                        },
                    },
                    _request_timeout=WRITE_TIMEOUT,
                )
        yield
    except Exception as exc:
        if shared:
            for remove in reversed(created):
                try:
                    remove(name, namespace, _request_timeout=WRITE_TIMEOUT)
                except KUBERNETES_ERRORS:
                    logger.exception("Failed to roll back %s/%s", namespace, name)
        if namespace_attempted:
            delete_namespace(core, namespace)
        if build_attempted:
            cleanup("docker", "image", "rm", image)
        if isinstance(exc, KUBERNETES_ERRORS):
            logger.warning("Kubernetes provisioning failed for %s: %s", namespace, exc)
            raise WorkloadError("Kubernetes provisioning failed. Check the backend logs.") from exc
        raise


def workload_url(context: str, namespace: str, name: str) -> str | None:
    host = f"{name}.{SERVICE_DOMAIN}"
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            ingress = client.NetworkingV1Api(api_client).read_namespaced_ingress(
                name, namespace, _request_timeout=READ_TIMEOUT,
            )
        if ingress.spec and ingress.spec.ingress_class_name == INGRESS_CLASS:
            if any(rule.host == host for rule in ingress.spec.rules or []):
                return f"http://{host}"
    except KUBERNETES_ERRORS as exc:
        if not isinstance(exc, ApiException) or exc.status != 404:
            logger.debug("Could not read Ingress for %s/%s", namespace, name)
    return None


def scale_deployment(context: str, namespace: str, name: str, replicas: int) -> int:
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            if find_hpa(client.AutoscalingV2Api(api_client), namespace, name):
                raise ScalingConflict("Disable autoscaling before setting replicas.")
            scale = client.AppsV1Api(api_client).patch_namespaced_deployment_scale(
                name, namespace, [{"op": "add", "path": "/spec/replicas", "value": replicas}],
                _request_timeout=WRITE_TIMEOUT,
            )
            return scale.spec.replicas
    except KUBERNETES_ERRORS as exc:
        if isinstance(exc, ApiException) and exc.status == 404:
            raise DeploymentNotFoundError("Deployment is missing from the cluster.") from exc
        logger.warning("Could not scale deployment %s/%s (%s)", namespace, name, type(exc).__name__)
        raise WorkloadError("Could not scale the Deployment in Kubernetes.") from exc


def secret_name(namespace, name):
    return f"{name}-environment" if namespace.startswith("idp-team-") else ENVIRONMENT_SECRET


def environment_variable_names(context: str, namespace: str, name: str) -> list[str]:
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            secret = client.CoreV1Api(api_client).read_namespaced_secret(
                secret_name(namespace, name), namespace, _request_timeout=READ_TIMEOUT,
            )
            return sorted(secret.data or {})
    except KUBERNETES_ERRORS as exc:
        if isinstance(exc, ApiException) and exc.status == 404:
            return []
        logger.warning("Could not read environment variable names for %s/%s", namespace, name)
        raise WorkloadError("Could not read environment variables from Kubernetes.") from None


def save_environment_variables(
    context: str, namespace: str, name: str, variables: dict[str, str],
) -> list[str]:
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            core = client.CoreV1Api(api_client)
            apps = client.AppsV1Api(api_client)
            apps.read_namespaced_deployment(name, namespace, _request_timeout=READ_TIMEOUT)
            data = {key: b64encode(value.encode("utf-8")).decode("ascii") for key, value in variables.items()}
            secret = save_environment_secret(core, namespace, data, secret_name(namespace, name))
            names = sorted(secret.data)
            environment = [
                {
                    "name": key,
                    "value": None,
                    "valueFrom": {
                        "$patch": "replace",
                        "secretKeyRef": {"name": secret_name(namespace, name), "key": key},
                    },
                }
                for key in names
            ]
            apps.patch_namespaced_deployment(
                name, namespace,
                {"spec": {"template": {
                    "metadata": {"annotations": {"idp.local/environment-revision": uuid4().hex}},
                    "spec": {"containers": [{"name": name, "env": environment}]},
                }}},
                _content_type="application/strategic-merge-patch+json",
                _request_timeout=WRITE_TIMEOUT,
            )
            return names
    except KUBERNETES_ERRORS as exc:
        if isinstance(exc, ApiException) and exc.status == 404:
            raise DeploymentNotFoundError("The workload is missing from Kubernetes.") from None
        logger.warning("Could not apply environment variables for %s/%s", namespace, name)
        raise WorkloadError("Kubernetes could not complete the update. Submit again to retry.") from None


def save_environment_secret(core, namespace: str, data: dict[str, str], key):
    patch_options = {
        "_content_type": "application/merge-patch+json",
        "_request_timeout": WRITE_TIMEOUT,
    }
    try:
        return core.patch_namespaced_secret(key, namespace, {"data": data}, **patch_options)
    except ApiException as exc:
        if exc.status != 404:
            raise

    try:
        return core.create_namespaced_secret(
            namespace,
            client.V1Secret(
                metadata=client.V1ObjectMeta(name=key),
                type="Opaque",
                data=data,
            ),
            _request_timeout=WRITE_TIMEOUT,
        )
    except ApiException as exc:
        if exc.status != 409:
            raise
    return core.patch_namespaced_secret(key, namespace, {"data": data}, **patch_options)


def workload_status(
    context: str, namespace: str, name: str,
) -> tuple[str, str | None, int | None, int | None]:
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            deployment = client.AppsV1Api(api_client).read_namespaced_deployment(
                name, namespace, _request_timeout=READ_TIMEOUT,
            )
            pods = client.CoreV1Api(api_client).list_namespaced_pod(
                namespace, label_selector=f"app={name}", _request_timeout=READ_TIMEOUT,
            ).items
    except KUBERNETES_ERRORS as exc:
        if isinstance(exc, ApiException) and exc.status == 404:
            return "Unknown", "Deployment is missing from the cluster.", None, None
        return "Unknown", "Could not read Kubernetes state.", None, None

    status = deployment.status
    desired = deployment.spec.replicas if deployment.spec.replicas is not None else 1
    available = (status.available_replicas or 0) if status is not None else 0
    if desired == 0:
        return "Pending", "Deployment is scaled to zero.", desired, available

    waiting_reasons = []
    for pod in pods:
        if pod.metadata.deletion_timestamp or pod.status is None:
            continue
        for container in pod.status.container_statuses or []:
            waiting = container.state.waiting if container.state else None
            reason = waiting.reason if waiting else None
            if reason == "CrashLoopBackOff":
                return reason, "A container is repeatedly exiting.", desired, available
            if reason:
                waiting_reasons.append(reason)

    if (status is not None
            and (status.observed_generation or 0) >= deployment.metadata.generation
            and status.updated_replicas == desired
            and status.replicas == desired
            and available >= desired):
        return "Running", None, desired, available
    detail = next(iter(waiting_reasons), "Waiting for the Deployment to become available.")
    return "Pending", detail, desired, available


def workload_logs(context: str, namespace: str, name: str) -> list[dict]:
    try:
        with config.new_client_from_config(context=context, persist_config=False) as api_client:
            core = client.CoreV1Api(api_client)
            pods = core.list_namespaced_pod(
                namespace, label_selector=f"app={name}", _request_timeout=READ_TIMEOUT,
            ).items
            entries = []
            for pod in sorted(pods, key=lambda pod: pod.metadata.name):
                statuses = {
                    status.name: status
                    for status in (pod.status.container_statuses or [] if pod.status else [])
                }
                for container in pod.spec.containers:
                    status = statuses.get(container.name)
                    previous = bool(status and status.restart_count and status.state and status.state.waiting)
                    entry = {
                        "pod": pod.metadata.name,
                        "container": container.name,
                        "previous": previous,
                        "logs": "",
                        "detail": None,
                    }
                    try:
                        entry["logs"] = core.read_namespaced_pod_log(
                            name=pod.metadata.name, namespace=namespace, container=container.name,
                            previous=previous, tail_lines=LOG_TAIL_LINES, limit_bytes=LOG_LIMIT_BYTES,
                            _request_timeout=READ_TIMEOUT,
                        )
                    except ApiException as exc:
                        if exc.status not in (400, 404):
                            raise
                        entry["detail"] = "Kubernetes has no logs available for this container instance."
                    entries.append(entry)
            return entries
    except KUBERNETES_ERRORS as exc:
        logger.warning("Could not read pod logs in namespace %s (%s)", namespace, type(exc).__name__)
        raise WorkloadError("Could not read logs from Kubernetes.") from exc


def delete_namespace(core: client.CoreV1Api, namespace: str) -> None:
    try:
        core.delete_namespace(namespace, _request_timeout=WRITE_TIMEOUT)
    except KUBERNETES_ERRORS as exc:
        if not isinstance(exc, ApiException) or exc.status != 404:
            logger.warning("Cleanup failed for namespace %s: %s", namespace, exc)


def cleanup(*argv: str) -> None:
    try:
        run_command(*argv)
    except WorkloadError:
        logger.warning("Cleanup failed: %s", " ".join(argv))


class ScalingConflict(WorkloadError):
    pass


def find_hpa(api, namespace, name):
    items = api.list_namespaced_horizontal_pod_autoscaler(namespace, _request_timeout=READ_TIMEOUT).items
    for item in items:
        target = item.spec.scale_target_ref
        if target.kind == "Deployment" and target.name == name:
            if item.metadata.name != name or (item.metadata.labels or {}).get("app.kubernetes.io/managed-by") != "idp":
                raise ScalingConflict("An external autoscaler controls this Deployment.")
            return item


def configure_scaling(context, namespace, name, payload=None):
    from app.services.generator import hpa_manifest

    try:
        with config.new_client_from_config(context=context, persist_config=False) as connection:
            api = client.AutoscalingV2Api(connection)
            current = find_hpa(api, namespace, name)
            if payload is None:
                if not current:
                    return {"autoscaling": None}
                spec = current.spec
                return {"autoscaling": {
                    "min_replicas": spec.min_replicas, "max_replicas": spec.max_replicas,
                    "target_cpu": spec.metrics[0].resource.target.average_utilization,
                }}
            options = payload.autoscaling
            if options is None:
                if current:
                    api.delete_namespaced_horizontal_pod_autoscaler(name, namespace, _request_timeout=WRITE_TIMEOUT)
            else:
                apps = client.AppsV1Api(connection)
                deployment = apps.read_namespaced_deployment(name, namespace, _request_timeout=READ_TIMEOUT)
                container = deployment.spec.template.spec.containers[0]
                changes = []
                if not container.resources or not (container.resources.requests or {}).get("cpu"):
                    changes.append({"name": container.name, "resources": {"requests": {"cpu": "200m"}}})
                patch = {}
                if changes:
                    patch["template"] = {"spec": {"containers": changes}}
                if deployment.spec.replicas == 0:
                    patch["replicas"] = options.min_replicas
                if patch:
                    apps.patch_namespaced_deployment(
                        name, namespace, {"spec": patch},
                        _content_type="application/strategic-merge-patch+json", _request_timeout=WRITE_TIMEOUT,
                    )
                body = hpa_manifest(name, options)
                if current:
                    body["metadata"]["resourceVersion"] = current.metadata.resource_version
                    api.replace_namespaced_horizontal_pod_autoscaler(name, namespace, body, _request_timeout=WRITE_TIMEOUT)
                else:
                    api.create_namespaced_horizontal_pod_autoscaler(namespace, body, _request_timeout=WRITE_TIMEOUT)
            return payload
    except KUBERNETES_ERRORS as exc:
        raise WorkloadError("Could not read or update autoscaling in Kubernetes.") from exc
