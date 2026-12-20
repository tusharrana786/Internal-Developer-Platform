# Foundry | Self-service FastAPI on Kubernetes

Phase 6 · Weeks 11–12 · Stage 14.5

I built an internal developer platform that takes a service name and team selection and turns them into a running FastAPI workload, a private repository and a deployment pipeline. Developers can inspect logs, change replica counts and manage environment variables from the same dashboard. I tested the generated application separately so reviewers can reproduce the experiment without access to my cluster or GitHub account.

## From a click to a running service

```mermaid
flowchart LR
  UI[React dashboard] -->|team and bearer token| API[FastAPI platform API]
  API -->|catalog| DB[(PostgreSQL)]
  API --> G[Scaffold generator]
  G --> ZIP[Downloadable ZIP]
  API -->|initial provisioning| K[kind team namespace]
  API -->|seed code and workflow| R[Private GitHub repository]
  R -->|push to main| A[GitHub Actions]
  A --> GHCR[Container registry]
  A -->|deploy through runner| K
  K -->|pull image| GHCR
  P[Prometheus] -->|scrape port 9100| K
  D[Grafana] --> P
```

| Engineering decision | Why it matters |
| --- | --- |
| [Generate the application and manifests together](IDP-Backend/app/services/generator.py) | The ZIP and provisioned workload share defaults for ports, probes, labels and metrics. |
| [Separate catalog data from live state](IDP-Backend/app/services/service.py) | PostgreSQL records service identity and repository references. Kubernetes supplies current replica status and logs. A cluster outage can affect dashboard reads. |
| [Scope workloads to teams](IDP-Backend/app/services/tenants.py) | Namespaces, role bindings, quotas and network policies limit access and resource use. Tenant services use ClusterIP and local port forwarding. Network enforcement depends on the cluster configuration. |
| [Give operators visibility](monitoring/) | Prometheus collects request and error counters separately from application traffic. Probe requests are excluded. CPU-based autoscaling depends on resource metrics and available quota. |

The platform API currently provisions Kubernetes resources directly. A FoundryApp custom resource and reconciliation controller are future work.

## Reproduce the demo

Use Python 3.12+ and Docker with Linux containers and Compose. Start in the repository root in PowerShell. The demo uses its own temporary build context and loopback ports. The root Compose file is for the platform database and can stay stopped.

```powershell
cd IDP-Backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$previousDatabase = $env:DATABASE_URL
try {
    $env:DATABASE_URL = "sqlite://"
    .\.venv\Scripts\python.exe -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) { throw "Backend tests failed" }
} finally {
    $env:DATABASE_URL = $previousDatabase
}
.\.venv\Scripts\python.exe release_demo.py
```

The [runner](IDP-Backend/release_demo.py) builds the generated Dockerfile, starts one [Compose service](IDP-Backend/compose.demo.yaml) and prints a JSON report on success. It removes the disposable project and local image on exit. The first build requires access to the base image and package index. Generated dependency ranges and the base image tag can change between builds.

### What to show in a two-minute recording

1. **0:00–0:30** Show the architecture and the generator. Point out the readiness probe on port 8000 and the separate metrics listener on 9100.
2. **0:30–1:00** Show the test summary and run the demo with a warm Docker cache. Explain that eight clients check the status and body of 500 health responses.
3. **1:00–1:30** Show the counter check. A deliberate request to /missing accounts for the extra request and the single 404. A probe with a Kubernetes user agent should leave the counters unchanged.
4. **1:30–2:00** Show the crash message and JSON. The runner sends SIGKILL to Uvicorn, observes one Docker restart, resolves the published port again, checks readiness and fresh counters, then sends a normal request.

## Recorded run

Windows host · Python 3.14.10 · Docker Engine 29.9.3 · Compose 5.7.1 · 2026-12-20 21:43 UTC

| Check | Observed result |
| --- | ---: |
| Backend suite with SQLite and mocked dependencies | 25 passed |
| Successful health responses | 500 / 500 |
| Throughput | 218.51 requests/s |
| Client latency p50 / p95 / p99 | 34.70 / 55.90 / 67.42 ms |
| Prometheus requests / 4xx / 5xx before crash | 501 / 1 / 0 |
| Docker restarts / requests after readiness probe | 1 / 0 |
| Crash command to confirmed healthy response | 2,402.78 ms |

Each worker opens a fresh HTTP connection per request. Percentiles use nearest rank. Throughput includes worker startup and completion. The intentional 404 and crash happen after the timed load. Recovery timing includes Docker CLI overhead and polling. Counters reset with the process, so historical trends require external scraping.

This single local run measures the generated health endpoint. It establishes neither sustained capacity nor availability during a crash. The release check fails on incorrect responses, counter mismatches or failed recovery. Timing values are observations without pass thresholds.

## Before a live platform demonstration

Use the [team setup and isolation checks](README.md#stage-14---multi-tenant-platform) to verify two identities, quota and network enforcement. Create a disposable service, inspect its logs and confirm a push changes the deployed image. Capture [Grafana metrics](README.md#stage-12-monitoring) and [CPU autoscaling](README.md#stage-13---cpu-autoscaling) separately. These live integration checks remain unverified in this run.
