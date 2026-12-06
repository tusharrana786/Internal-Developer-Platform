from pathlib import Path
from tempfile import TemporaryDirectory
import textwrap
import zipfile

from pydantic import TypeAdapter

from app.schemas.service import ServiceName

ROOT_DIR = Path(__file__).resolve().parents[2]
GENERATED_DIR = ROOT_DIR / "generated"
service_name_adapter = TypeAdapter(ServiceName)


def create_main_py(service_dir: Path, service_name: str):
    content = textwrap.dedent(f"""\
    from fastapi import FastAPI

    app = FastAPI(title="{service_name}")


    @app.get("/health")
    def health():
        return {{"status": "ok"}}
    """)

    (service_dir / "main.py").write_text(content)

def create_requirements(service_dir: Path):
    content = textwrap.dedent("""\
    fastapi
    uvicorn[standard]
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

def create_deployment_yaml(service_dir: Path, service_name: str, image: str | None = None):
    image = image or f"{service_name}:latest"
    content = textwrap.dedent(f"""\
    apiVersion: apps/v1
    kind: Deployment

    metadata:
      name: "{service_name}"

    spec:
      replicas: 1

      selector:
        matchLabels:
          app: "{service_name}"

      template:
        metadata:
          labels:
            app: "{service_name}"

        spec:
          containers:
            - name: "{service_name}"
              image: "{image}"
              imagePullPolicy: IfNotPresent
              ports:
                - containerPort: 8000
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

def generate_fastapi_service(service_name: str) -> Path:
    service_name = service_name_adapter.validate_python(service_name)
    service_dir = GENERATED_DIR / service_name
    zip_path = GENERATED_DIR / f"{service_name}.zip"

    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    if service_dir.resolve() != GENERATED_DIR.resolve() / service_name or service_dir.is_symlink():
        raise ValueError("Generated service directory must be inside the output directory")

    with TemporaryDirectory(dir=GENERATED_DIR) as temporary_directory:
        staging_dir = Path(temporary_directory) / service_name
        staging_dir.mkdir()
        create_main_py(staging_dir, service_name)
        create_requirements(staging_dir)
        create_dockerfile(staging_dir)
        create_deployment_yaml(staging_dir, service_name)
        create_service_yaml(staging_dir, service_name)

        staged_zip = staging_dir.parent / zip_path.name
        files = sorted(staging_dir.iterdir())
        with zipfile.ZipFile(staged_zip, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for file in files:
                zip_file.write(file, f"{service_name}/{file.name}")

        service_dir.mkdir(exist_ok=True)
        for file in files:
            file.replace(service_dir / file.name)
        staged_zip.replace(zip_path)

    return zip_path
