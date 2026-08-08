from pathlib import Path
import shutil
import textwrap
import zipfile

ROOT_DIR = Path(__file__).resolve().parents[2]
GENERATED_DIR = ROOT_DIR / "generated"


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

def create_deployment_yaml(service_dir: Path, service_name: str):
    content = textwrap.dedent(f"""\
    apiVersion: apps/v1
    kind: Deployment

    metadata:
      name: {service_name}

    spec:
      replicas: 1

      selector:
        matchLabels:
          app: {service_name}

      template:
        metadata:
          labels:
            app: {service_name}

        spec:
          containers:
            - name: {service_name}
              image: {service_name}:latest
              ports:
                - containerPort: 8000
    """)

    (service_dir / "deployment.yaml").write_text(content)

def create_service_yaml(service_dir: Path, service_name: str):
    content = textwrap.dedent(f"""\
    apiVersion: v1
    kind: Service

    metadata:
      name: {service_name}

    spec:
      selector:
        app: {service_name}

      ports:
        - port: 8000
          targetPort: 8000

      type: ClusterIP
    """)

    (service_dir / "service.yaml").write_text(content)

def generate_fastapi_service(service_name: str) -> Path:
    service_dir = GENERATED_DIR / service_name

    if service_dir.exists():
        shutil.rmtree(service_dir)

    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    service_dir.mkdir(parents=True, exist_ok=True)

    create_main_py(service_dir, service_name)
    create_requirements(service_dir)
    create_dockerfile(service_dir)
    create_deployment_yaml(service_dir, service_name)
    create_service_yaml(service_dir, service_name)

    zip_path = GENERATED_DIR / f"{service_name}.zip"

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for file in service_dir.rglob("*"):
            if file.is_file():
                zip_file.write(
                    file,
                    file.relative_to(service_dir.parent)
                )

    return zip_path