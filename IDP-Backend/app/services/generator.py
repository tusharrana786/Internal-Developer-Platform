from pathlib import Path
from tempfile import TemporaryDirectory
import textwrap
import zipfile
import yaml

from pydantic import TypeAdapter

from app.schemas.service import ServiceName

ROOT_DIR = Path(__file__).resolve().parents[2]
GENERATED_DIR = ROOT_DIR / "generated"
service_name_adapter = TypeAdapter(ServiceName)


def create_main_py(service_dir: Path, service_name: str):
    content = textwrap.dedent(f"""\
    from contextlib import asynccontextmanager

    from fastapi import FastAPI
    from prometheus_client import Counter, start_http_server

    requests = Counter("idp_requests", "HTTP requests excluding Kubernetes probes")
    errors = Counter("idp_errors", "HTTP errors by status class", ["code"])
    errors.labels("4xx")
    errors.labels("5xx")


    @asynccontextmanager
    async def lifespan(app):
        server, thread = start_http_server(9100)
        try:
            yield
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


    app = FastAPI(title="{service_name}", lifespan=lifespan)


    @app.middleware("http")
    async def observe(request, call_next):
        if request.url.path == "/health" and request.headers.get("user-agent", "").startswith("kube-probe/"):
            return await call_next(request)
        requests.inc()
        try:
            response = await call_next(request)
        except Exception:
            errors.labels("5xx").inc()
            raise
        if 400 <= response.status_code < 600:
            errors.labels(f"{{response.status_code // 100}}xx").inc()
        return response


    @app.get("/health")
    def health():
        return {{"status": "ok"}}
    """)

    (service_dir / "main.py").write_text(content)

def create_requirements(service_dir: Path):
    content = textwrap.dedent("""\
    fastapi
    uvicorn[standard]
    prometheus-client>=0.21,<1
    """)

    (service_dir / "requirements.txt").write_text(content)

def create_dockerfile(service_dir: Path):
    content = textwrap.dedent("""\
    FROM python:3.12-slim

    WORKDIR /app

    COPY requirements.txt .

    RUN pip install --no-cache-dir -r requirements.txt

    COPY main.py .

    EXPOSE 8000

    CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
    """)

    (service_dir / "Dockerfile").write_text(content)

def create_deployment_yaml(service_dir: Path, service_name: str, image: str | None = None, replicas: int = 1):
    image = image or f"{service_name}:latest"
    content = textwrap.dedent(f"""\
    apiVersion: apps/v1
    kind: Deployment

    metadata:
      name: "{service_name}"

    spec:
      replicas: {replicas}

      selector:
        matchLabels:
          app: "{service_name}"

      template:
        metadata:
          labels:
            app: "{service_name}"
            idp-monitoring: enabled

        spec:
          containers:
            - name: "{service_name}"
              image: "{image}"
              resources:
                requests: {{cpu: "200m", memory: "128Mi"}}
                limits: {{cpu: "500m", memory: "256Mi"}}
              imagePullPolicy: IfNotPresent
              ports:
                - containerPort: 8000
                - name: metrics
                  containerPort: 9100
              readinessProbe:
                httpGet:
                  path: /health
                  port: 8000
    """)

    (service_dir / "deployment.yaml").write_text(content)

def create_service_yaml(service_dir: Path, service_name: str):
    content = textwrap.dedent(f"""\
    apiVersion: v1
    kind: Service

    metadata:
      name: "{service_name}"

    spec:
      selector:
        app: "{service_name}"

      ports:
        - port: 8000
          targetPort: 8000

      type: ClusterIP
    """)

    (service_dir / "service.yaml").write_text(content)

def hpa_manifest(name, options):
    return {
        "apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler",
        "metadata": {"name": name, "labels": {"app.kubernetes.io/managed-by": "idp"}},
        "spec": {
            "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": name},
            "minReplicas": options.min_replicas, "maxReplicas": options.max_replicas,
            "metrics": [{"type": "Resource", "resource": {
                "name": "cpu", "target": {"type": "Utilization", "averageUtilization": options.target_cpu},
            }}],
        },
    }


def generate_fastapi_service(service_name: str, autoscaling=None, *, directory=None) -> Path:
    output = directory or GENERATED_DIR
    service_name = service_name_adapter.validate_python(service_name)
    service_dir = output / service_name
    zip_path = output / f"{service_name}.zip"

    output.mkdir(parents=True, exist_ok=True)
    if service_dir.resolve() != output.resolve() / service_name or service_dir.is_symlink():
        raise ValueError("Generated service directory must be inside the output directory")

    with TemporaryDirectory(dir=output) as temporary_directory:
        staging_dir = Path(temporary_directory) / service_name
        staging_dir.mkdir()
        create_main_py(staging_dir, service_name)
        create_requirements(staging_dir)
        create_dockerfile(staging_dir)
        create_deployment_yaml(staging_dir, service_name, replicas=autoscaling.min_replicas if autoscaling else 1)
        create_service_yaml(staging_dir, service_name)

        if autoscaling:
            (staging_dir / "hpa.yaml").write_text(yaml.safe_dump(hpa_manifest(service_name, autoscaling)))

        staged_zip = staging_dir.parent / zip_path.name
        files = sorted(staging_dir.iterdir())
        with zipfile.ZipFile(staged_zip, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for file in files:
                zip_file.write(file, f"{service_name}/{file.name}")

        service_dir.mkdir(exist_ok=True)
        for file in files:
            file.replace(service_dir / file.name)
        if not autoscaling:
            (service_dir / "hpa.yaml").unlink(missing_ok=True)
        staged_zip.replace(zip_path)

    return zip_path
