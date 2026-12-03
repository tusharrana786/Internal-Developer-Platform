# Agent handoff

Read [README.md](README.md) for the project goal, local setup, smoke checks, and the backlog before Stage 3. This checkout contains the Stage 1 create flow and Stage 2 local scaffold generation.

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

## Working on the baseline

- Treat `POST /services` as the catalog write and `POST /services/generate` as the separate local artifact operation until the service lifecycle is defined. Check the React client and API docs together when changing either contract.
- Keep database credentials in local configuration. Use a disposable PostgreSQL database for checks because startup creates the table and the create endpoint commits writes.
- For smoke checks use a fresh service name and confirm that both the folder and ZIP are under `IDP-Backend/generated/`. `IDP-Backend/generated/auth-service/main.py` is a tracked sample. The generator is the source for new scaffold output.
- Verify changes through the relevant route and UI action. For generator changes, inspect the ZIP member names, confirm the Deployment and Service agree on labels and ports, and exercise missing-download and repeat-generation behavior.
- Keep Git provisioning, cluster writes, ingress, monitoring, and automated deployment for their respective implementation stages. Stage 3 scope is still to be agreed.
