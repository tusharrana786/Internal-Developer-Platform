# Agent handoff

Read [README.md](README.md) for the project goal, local setup, smoke checks, and backlog.

## Code map

| Area | Entry point |
| --- | --- |
| React UI | `IDP-Frontend/src/App.tsx` |
| Frontend API and HTTP configuration | `IDP-Frontend/src/api/` |
| FastAPI startup and CORS | `IDP-Backend/app/main.py` |
| Service and ZIP routes | `IDP-Backend/app/controllers/serviceController.py` |
| Request schemas | `IDP-Backend/app/schemas/service.py` |
| Catalog persistence | `IDP-Backend/app/services/service.py`, `IDP-Backend/app/models/service.py`, and `IDP-Backend/app/db/` |
| Scaffold templates and ZIP creation | `IDP-Backend/app/services/generator.py` |
| Local kind provisioning | `IDP-Backend/app/services/kubernetes.py` |

## Working on the baseline

- `POST /services` creates the kind workload, seeds a private GitHub repository and its Actions workflow, and records both references. `GET /services` reads live status and the Ingress through the Kubernetes client and returns the recorded repository URL. `POST /services/generate` generates the standalone ZIP. Check the React client and API docs together when changing these contracts.
- Keep database credentials in local configuration. Use a disposable PostgreSQL database for checks because startup creates the table and the create endpoint commits writes.
- For smoke checks use a fresh service name and confirm that both the folder and ZIP are under `IDP-Backend/generated/`. `IDP-Backend/generated/auth-service/main.py` is a tracked sample. The generator is the source for new scaffold output.
- Verify changes through the relevant route and UI action. For generator changes, inspect the ZIP member names, confirm the Deployment and Service agree on labels and ports, and exercise missing-download and repeat-generation behavior.
- Stage 12 uses `monitoring/` for Prometheus discovery and Grafana provisioning. Keep generated metrics and Pod labels aligned with those files.
