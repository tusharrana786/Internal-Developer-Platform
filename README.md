# Internal Developer Platform

The goal is a self-service **Create Service** workflow that creates a Git repository, scaffolds a FastAPI app, provisions a Kubernetes Deployment and ingress, configures monitoring, and deploys the service automatically.

The current prototype runs locally. React and Vite provide the UI, FastAPI exposes the API, SQLAlchemy writes service metadata to PostgreSQL, and the scaffold generator writes files to local disk.

## Where we left off

| Stage | Implemented | Remaining |
| --- | --- | --- |
| 1 · Service catalog | **Create Service** sends `POST /services` with a name and `runtime: "fastapi"`. PostgreSQL stores the record with a unique name and a generated ID. | List, read, update, and delete endpoints and their UI. |
| 2 · Boilerplate generation | **Generate & Download ZIP** sends `POST /services/generate`, then downloads the archive through `GET /services/download/{service_name}`. Both routes validate scaffold names. The backend writes the service folder and atomically publishes the ZIP under `IDP-Backend/generated/`. | Settle how artifacts belong to catalog entries. |

The catalog and generator are independent. Generation accepts a service name whether or not a matching catalog record exists. The UI currently sends `python` for generation, and the generator always produces FastAPI. Git provisioning, image publishing, cluster operations, ingress, monitoring, and automated deployment are future work.

For `auth-service`, the ZIP contains these files under `auth-service/`:

```text
auth-service/
├── Dockerfile
├── main.py
├── requirements.txt
├── deployment.yaml
└── service.yaml
```

The generated app serves `/health` on port `8000`. The Deployment references `auth-service:latest`, and the Service routes cluster-internal traffic to port `8000`. Running that Deployment would require making the image available to the cluster.

## Run locally

Use Python 3.12, Node.js 22.13 or later in the 22.x line (or Node.js 24), npm, and PostgreSQL. Commands below are for PowerShell from the repository root.

For first-time setup, copy `IDP-Backend/.env.example` to `IDP-Backend/.env`. With Docker Compose, set `POSTGRES_PASSWORD` in that file and replace `YOUR_PASSWORD` in `DATABASE_URL` with the same password. Percent-encode special characters in the URL password.

```powershell
docker compose --env-file IDP-Backend/.env up -d --wait postgres
```

Compose starts PostgreSQL 18 and initializes the `idp` database on first startup. It binds to `127.0.0.1:5432` and stores its data in a named volume. If port `5432` is occupied, set `POSTGRES_PORT=5433` in the same `.env` and update the port in `DATABASE_URL`. To stop the container while retaining the database, run `docker compose --env-file IDP-Backend/.env down`. The image uses `POSTGRES_PASSWORD` when initializing an empty volume. Changing it afterward requires changing the password in PostgreSQL too. [Official PostgreSQL image documentation](https://hub.docker.com/_/postgres)

If you already run PostgreSQL locally, create the `idp` database there and set `DATABASE_URL` to your existing connection string. The database must be reachable when the backend imports the application and creates the table.

In the backend terminal:

```powershell
Set-Location IDP-Backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

FastAPI's interactive API docs are at `http://localhost:8000/docs`.

In a second terminal, from the repository root:

```powershell
Set-Location IDP-Frontend
npm ci
npm run dev -- --port 5173 --strictPort
```

Open `http://localhost:5173`. The frontend points to `http://localhost:8000`, and the backend allows the `http://localhost:5173` origin.

## Smoke check

1. Open `http://localhost:8000/health` and expect `{"status":"healthy"}`. This endpoint reports API liveness.
2. Enter a fresh name such as `auth-service-demo` and click **Create Service**. Verify the `POST /services` response in the browser network panel or run `SELECT id, name, runtime FROM services;` in PostgreSQL. The UI currently lacks create-success feedback.
3. Click **Generate & Download ZIP**. Expect a ZIP containing the five files above under one top-level service folder. Check that the Deployment pod labels match the Service selector.
4. From `IDP-Backend`, run `.\.venv\Scripts\python.exe -m unittest discover -s tests` to check generator validation and regeneration without a database.
5. Run `npm run lint` and `npm run build` from `IDP-Frontend`.

The catch-up review verified the routes, template contents, and UI wiring from source. The backend and browser flows still need a runtime pass. The review environment had no Python on `PATH`, PostgreSQL was stopped, and Node.js `20.13.1` was below the frontend toolchain's minimum.

## Before Stage 3

1. **Plan database migrations before the schema evolves.** Startup currently creates missing tables. Configure the frontend API URL and backend CORS origin through environment settings if they need to differ from local defaults.
2. **Finish Stage 1 catalog CRUD.** Add list, detail, update, and delete flows, return a clear `409` for duplicate names, and surface actionable errors and success feedback in the UI. Define what renaming or deleting a catalog entry means once it owns artifacts.
3. **Give each scaffold a clear owner.** Decide how the one-click workflow associates a ZIP with its catalog record and handles failures between database writes and file generation. Standardize on `fastapi` while preserving compatibility with the current generation client. Return a download URL without exposing the server's absolute path. Decide how generated files are retained and ignored by Git. One generated sample file is currently tracked.
4. **Verify the baseline.** Add API coverage for persistence, duplicates, invalid names, and missing downloads. Build and run the generated image, check `/health`, and validate both manifests before introducing cluster integration. Agree on the Stage 3 scope once the baseline is verified.

See [Service Generation API](service-generation-api.md) for the ZIP endpoints and [agent.md](agent.md) for contributor handoff notes.
