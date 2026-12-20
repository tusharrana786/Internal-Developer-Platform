"""Exercise one disposable generated workload using Docker Compose."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPConnection
import json
from math import ceil
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4

from app.services.generator import generate_fastapi_service

COUNT, WORKERS = 500, 8


def get(address, path="/health", expected=200, probe=False):
    start = perf_counter()
    connection = HTTPConnection(address, timeout=2)
    try:
        headers = {"User-Agent": "kube-probe/demo"} if probe else {}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        body = response.read().decode()
        if response.status != expected or (path == "/health" and json.loads(body) != {"status": "ok"}):
            raise RuntimeError(f"Unexpected response for {path}: {response.status}")
        return (perf_counter() - start) * 1000, body
    finally:
        connection.close()


def ready(address):
    deadline = perf_counter() + 30
    while True:
        try:
            get(address, probe=True)
            return
        except (OSError, EOFError):
            if perf_counter() >= deadline:
                raise
            sleep(0.1)


def metrics(address):
    lines = get(address, "/metrics")[1].splitlines()
    return {key: float(value) for key, value in
            (line.split() for line in lines if line.startswith(("idp_requests_total ", "idp_errors_total{")))}


def exercise(directory):
    name = "demo-api"
    generate_fastapi_service(name, directory=directory)
    project = "foundry-" + uuid4().hex[:12]
    command = ["docker", "compose", "-p", project, "-f", str(Path(__file__).with_name("compose.demo.yaml"))]

    def compose(*args, capture=False):
        return subprocess.run(command + list(args), check=True, text=True, stdout=subprocess.PIPE if capture else None,
                              env=dict(os.environ, SAMPLE_DIR=str(directory / name))).stdout

    def address(port):
        return compose("port", "sample", str(port), capture=True).strip()

    try:
        compose("up", "-d", "--build")
        api = address(8000)
        ready(api)
        start = perf_counter()
        with ThreadPoolExecutor(WORKERS) as pool:
            samples = sorted(pool.map(lambda _: get(api)[0], range(COUNT)))
        duration = perf_counter() - start
        get(api, "/missing", 404)
        counters = metrics(address(9100))
        if counters != {"idp_requests_total": COUNT + 1, 'idp_errors_total{code="4xx"}': 1,
                        'idp_errors_total{code="5xx"}': 0}:
            raise RuntimeError(counters)

        container = compose("ps", "-q", "sample", capture=True).strip()
        print("Load and counter checks passed. Killing the sample Uvicorn process...", flush=True)
        start = perf_counter()
        compose("exec", "-T", "sample", "sh", "-c", 'kill -9 $(cat /tmp/server.pid)')
        while True:
            state = subprocess.check_output([
                "docker", "inspect", "--format", "{{.RestartCount}} {{.State.Status}}", container
            ], text=True).strip()
            if state == "1 running":
                break
            if perf_counter() - start > 30:
                raise RuntimeError(f"Expected one Docker restart, observed {state}")
            sleep(0.1)
        api = address(8000)
        ready(api)
        recovery = perf_counter() - start
        if metrics(address(9100)).get("idp_requests_total") != 0:
            raise RuntimeError("Expected fresh counters after restart")
        get(api)
        return dict(utc=datetime.now(timezone.utc).isoformat(), successes=COUNT, workers=WORKERS,
                    requests_per_second=round(COUNT / duration, 2), counters=counters,
                    latency_ms={str(p): round(samples[ceil(p * COUNT / 100) - 1], 2) for p in (50, 95, 99)},
                    restart_check_ms=round(recovery * 1000, 2))
    finally:
        compose("down", "--rmi", "local")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(exercise(Path(folder)), indent=2))
