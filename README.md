# Internal Developer Platform

**[Stage 14.5 · Portfolio walkthrough and release evidence](SHOWCASE.md)** covers the architecture through Stage 14, a reproducible crash and load demo, and the limits of the measurements.

**Stage 14 changes setup.** Follow [team onboarding](#stage-14---multi-tenant-platform) before using the dashboard. Older unauthenticated API examples require a bearer token and team header. Shared ingress examples apply only to legacy workloads.

The goal is a self-service **Create Service** workflow that creates a Git repository, scaffolds a FastAPI app, provisions a Kubernetes Deployment and ingress, configures monitoring, and deploys the service automatically.

The platform runs locally and uses GitHub for service repositories, CI, and container images. React and Vite provide the UI, FastAPI exposes the API, and SQLAlchemy writes service metadata to PostgreSQL.

## Where we left off

| Stage | Implemented | Remaining |
| --- | --- | --- |
| 1 · Service catalog | PostgreSQL stores service records with a unique name and a generated ID. | List, read, update, and delete endpoints and their UI. |
| 2 · Boilerplate generation | **Generate & Download ZIP** sends `POST /services/generate`, then downloads the archive through `GET /services/download/{service_name}`. Both routes validate scaffold names. The backend writes the service folder and atomically publishes the ZIP under `IDP-Backend/generated/`. | Define artifact retention. |
| 3 · Docker integration | Docker builds images for generated FastAPI services. | Image publishing. |
| 4 · Local Kubernetes | **Create Service** loads the image into kind and applies a Deployment and Service. | Workload lifecycle controls. |
| 5 · Deploy and track services | **Create Service** saves the workload after applying manifests. The dashboard polls Kubernetes and shows live workload status. | |
| 6 · Python Kubernetes client | **Create Service** creates Kubernetes resources through the Python client. The dashboard reads Deployment and Pod status through the same client. | |
| 7 · Logs | **View Logs** reads recent container output directly from Kubernetes. | |
| 8 · Scaling | **Scale Service** updates the desired replica count and shows available replicas as Kubernetes reconciles the Deployment. | |
| 9 · Secrets | **Environment Variables** saves credentials in a Kubernetes Secret and rolls out the service with the updated environment. | |
| 10 · Domains | **Create Service** provisions `http://<name>.myplatform.local` through a Kubernetes Ingress. The catalog links to the service's health endpoint. | |
| 11 · CI/CD | **Create Service** seeds a private GitHub repository. Pushes to `main` build and publish an image to GHCR, then deploy it to kind through a shared Windows runner. | |
| 12 · Monitoring | [Prometheus and Grafana](#stage-12-monitoring) track generated FastAPI services in kind. | |
| 13 · Autoscaling | CPU targets drive Kubernetes Horizontal Pod Autoscalers. | |
| 14 · Multi-tenancy | Team namespaces, roles, quotas and network policies isolate workloads. | Validate isolation in each target cluster. |
| 14.5 · Testing and release | [Exercise a generated service](SHOWCASE.md) under load and force a process crash. | Live cluster and delivery checks remain separate. |

The standalone ZIP action accepts any valid scaffold name and always produces FastAPI. The create action requires `runtime: "fastapi"`.

For `auth-service`, the ZIP contains these files under `auth-service/`:

```text
auth-service/
├── Dockerfile
├── main.py
├── requirements.txt
├── deployment.yaml
└── service.yaml
```

The generated app serves `/health` on port `8000`. The ZIP's Deployment references `auth-service:latest`. **Create Service** uses a unique image tag for each build and runs the workload in its own namespace. The Service routes cluster-internal traffic to port `8000`.

## Run locally

Use Python 3.12, Node.js 22.13 or later in the 22.x line (or Node.js 24), npm, and PostgreSQL. Commands below are for PowerShell from the repository root.

Start Docker Desktop in Linux container mode on Windows. The backend needs the `docker` CLI on its PATH and access to the local Docker engine. Run `docker version` from the backend terminal to verify access. The first build may download the base image and Python packages.

With `kind` on the backend terminal's PATH, run `kind get clusters`. If you need a cluster, run `kind create cluster --name kind`. If you use a different kind cluster name, set `KIND_CLUSTER_NAME` in `IDP-Backend/.env`. The Python Kubernetes client loads the corresponding `kind-<name>` context from the backend user's kubeconfig. The manual inspection and port-forward commands below use `kubectl`.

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

## Local service domains

New deployments get one Ingress in their workload namespace. `POST /services` returns its base `url`, and `GET /services` returns that URL when the Ingress is present. Earlier deployments remain accessible through **Connect locally**. The backend's cluster credentials need `create` and `get` access to `ingresses` in the `networking.k8s.io` API group.

Set up the shared routing once for the local cluster. Use Helm and kubectl, and set `$context` to match the backend's `KIND_CLUSTER_NAME`.

```powershell
$context = 'kind-idp-cluster'
helm repo add traefik https://traefik.github.io/charts
helm repo update traefik
helm upgrade --install traefik traefik/traefik --kube-context $context --namespace traefik --create-namespace --set service.type=ClusterIP --wait
kubectl --context $context -n traefik port-forward --address 127.0.0.1 service/traefik 80:80
```

Keep the shared forward running. It serves every domain on local HTTP port 80. [Traefik Kubernetes setup](https://doc.traefik.io/traefik/setup/kubernetes/)

From the repository root in a second terminal, start the wildcard DNS server. Local TCP and UDP port 53 must be available.

```powershell
$corefile = (Resolve-Path .\local-dns.Corefile).Path
docker run -d --name idp-local-dns --publish 127.0.0.1:53:53/udp --publish 127.0.0.1:53:53/tcp --mount "type=bind,source=$corefile,target=/Corefile,readonly" coredns/coredns:1.14.2 -conf /Corefile
```

In an administrator PowerShell terminal, route Windows DNS queries for this suffix to CoreDNS. Run this once per workstation. Configure browser Secure DNS to use the system resolver if it bypasses the rule for `.local`.

```powershell
Add-DnsClientNrptRule -Namespace '.myplatform.local' -NameServers '127.0.0.1' -DisplayName 'IDP local service domains'
Clear-DnsClientCache
Resolve-DnsName auth-service-demo.myplatform.local -Type A -DnsOnly
```

Expect `127.0.0.1`, even before creating that service. After creating `auth-service-demo` and waiting for **Running**, open `http://auth-service-demo.myplatform.local/health` and expect `{"status":"ok"}`. If DNS fails, try `curl.exe --noproxy '*' --resolve auth-service-demo.myplatform.local:80:127.0.0.1 http://auth-service-demo.myplatform.local/health` to check the HTTP route directly. Use `kubectl --context $context get ingress -A` to inspect host rules. [CoreDNS template plugin](https://coredns.io/plugins/template/) · [Windows DNS policy](https://learn.microsoft.com/powershell/module/dnsclient/add-dnsclientnrptrule)

- **DNS** resolves each service hostname to the shared loopback IP.
- **Ingress** declares which Kubernetes Service and port receive requests for that hostname. [Kubernetes Ingress](https://kubernetes.io/docs/concepts/services-networking/ingress/)
- **Reverse proxy** is Traefik's role at request time. It reads the HTTP `Host` header, matches the Ingress rule, and forwards the request to the service's ready Pods. [Traefik Ingress provider](https://doc.traefik.io/traefik/reference/install-configuration/providers/kubernetes/kubernetes-ingress/)

To tear down local routing, stop the port-forward with Ctrl+C, run `docker rm -f idp-local-dns`, and remove the **IDP local service domains** NRPT rule from an administrator PowerShell terminal.

## GitHub CI/CD

Set up GitHub before using **Create Service**. The platform provisions repositories in an organization, where one runner can accept jobs from multiple private repositories.

1. In a GitHub organization dedicated to your trusted services, enable Actions and allow members to create private repositories. Allow private GitHub Packages creation so the publish job can create GHCR packages.
2. In the **organization's** settings, go to **Actions → Runners → New self-hosted runner**. Register a Windows runner using GitHub's instructions and add `kind-local` under **additional labels**. Give its runner group access to all private repositories in this organization so it can pick up work for newly created repos. Keep `.\run.cmd` running. Install `docker`, `kind`, and `kubectl` on the runner's PATH and verify its Windows account can reach the cluster, for example with `kubectl --context kind-idp-cluster get deployments -A`. Use a runner host and organization where only trusted users can modify workflows. [Runner group access](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/manage-access)
3. Create a fine-grained GitHub personal access token with the organization as its resource owner and access to all its repositories, including future ones. Grant **Administration**, **Contents**, and **Workflows** read/write permissions. Administration lets the backend create repositories and clean up repositories it just created after a failed initial push. Approve the token in the organization if required. [GitHub repository API permissions](https://docs.github.com/en/rest/repos/repos#create-an-organization-repository)
4. Set `GITHUB_ORGANIZATION` and `GITHUB_PROVISIONING_TOKEN` in `IDP-Backend/.env`, set `KIND_CLUSTER_NAME` to the cluster the runner can reach, and restart the backend. Git must be on the backend's PATH. The provisioning token stays on the backend.

Create a fresh service and open the repository link on its catalog card. The platform starts the initial kind workload and pushes the FastAPI source, Dockerfile, requirements, and `.github/workflows/deploy.yml` to the private repository's `main` branch. The generated workflow already contains its cluster, namespace, and Deployment name.

- The **publish** job builds the image on GitHub, tags it with the commit SHA, and pushes to GHCR.
- The **deploy** job uses its GitHub job token to pull the private image, loads that image into local kind, updates the existing Deployment, and waits for rollout. The workload uses `IfNotPresent` so it can start using the locally loaded image. [GitHub image publishing](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images) · [kind image loading](https://kind.sigs.k8s.io/docs/user/quick-start/#loading-an-image-into-your-cluster)

Check the first run under the new repository's **Actions** tab. Then change the app's `/health` response and push to `main`. After both jobs pass, check the updated response at the existing service domain. The standalone ZIP download is still available without GitHub setup.

## Smoke check

1. Open `http://localhost:8000/health` and expect `{"status":"healthy"}`. This endpoint reports API liveness.
2. Enter a fresh name such as `auth-service-demo` and click **Create Service**. The dashboard refreshes every five seconds while the tab is active. Once the service shows **Running**, open its domain link with the shared routing above or use **Connect locally** to forward the Service directly. Expect `{"status":"ok"}`.
3. Click **Generate & Download ZIP**. Expect a ZIP containing the five files above under one top-level service folder. Check that the Deployment pod labels match the Service selector.
4. From `IDP-Backend`, run `.\.venv\Scripts\python.exe -m unittest discover -s tests` to check scaffold generation and the create workflow with an in-memory catalog, mocked Docker and kind commands, and mocked Kubernetes API calls.
5. Run `npm run lint` and `npm run build` from `IDP-Frontend`.

Invalid create requests return `422`, duplicate catalog names return `409`, and provisioning failures return `503`. If provisioning fails before the workload is recorded, the backend rolls back the catalog insert and attempts to delete the workload namespace and local Docker image. Once manifests are applied and the catalog commit succeeds, startup failures stay visible on the dashboard. Existing catalog entries from earlier stages have no saved workload reference and show **Unknown**.

## Scale a service

On a tracked service, set **Replicas** to 3 and click **Scale Service**. Once the dashboard shows 3 available out of 3 desired, set it to 10 and submit again. Watch the available count catch up on the next dashboard refreshes or inspect the Deployment, ReplicaSets, and Pods directly with `kubectl --context <context> -n <namespace> get deployments,replicasets,pods --watch`. Set replicas to 0 to stop the Pods, or enter a positive count to bring them back.

`PATCH /services/{service_id}/scale` accepts a nonnegative integer in a JSON body such as `{"replicas":10}`. The response reports the count recorded by Kubernetes. The backend patches the Deployment's `scale` subresource using the saved workload reference. The cluster credentials need permission to patch `deployments/scale` in the workload namespace.

The Deployment's replica count expresses **desired state**. The Deployment controller updates its active **ReplicaSet**, which creates or deletes Pods to reach that count. This ongoing work is **reconciliation**. Available replicas can lag behind the target while new Pods start and pass readiness checks. Scaling changes the count without changing the Pod template, so a scale operation by itself does not create a new ReplicaSet.

## View container logs

On a tracked workload, click **View Logs**. The panel groups output by pod and container. Click **Refresh Logs** to fetch another snapshot. After opening the forwarded health endpoint, refresh to see the HTTP request in the FastAPI server output.

`GET /services/{service_id}/logs` uses the catalog's saved Kubernetes context and namespace. It lists Pods with the service's `app` label and calls `CoreV1Api.read_namespaced_pod_log` for each application container. Each entry includes the pod name, container name, whether the output is from the previous instance, and up to 200 recent lines and 64 KiB of output. When a container is waiting after a restart, the viewer requests the previous instance's logs. Cluster credentials need permission to list `pods` and get `pods/log` in the workload namespace.

A **Pod** is Kubernetes' unit of scheduling. It can contain one or more **containers**, each running its own processes from an image. Kubernetes captures each container's standard output and standard error separately. For example, if the Deployment has two replicas, each Pod's FastAPI access logs show the requests handled by that replica. A replacement Pod has its own log output.

## Configure environment variables

Open **Environment Variables**, choose a deployed service, and save a name and value. Try `DATABASE_URL` and `JWT_SECRET` with disposable values. The page lists saved names. To rotate a value, enter the same name and save the new value.

The backend creates or updates an Opaque Secret called `idp-environment` in the service's namespace. It puts `secretKeyRef` entries in the Deployment's container environment and rolls out new Pods so they start with the updated values. A save can be retried if the Secret write succeeds and the Deployment patch fails. Cluster credentials need `get`, `create`, and `patch` on Secrets and `get` and `patch` on Deployments.

Check the Secret's keys and rollout status without printing values. Use the context, namespace, and service name from the catalog.

```powershell
kubectl --context <context> -n <namespace> describe secret idp-environment
kubectl --context <context> -n <namespace> rollout status deployment/<service-name>
```

- Use a **ConfigMap** for non-confidential settings such as `LOG_LEVEL`. Pods can consume entries as environment variables or mounted files. [Kubernetes ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)
- Use a **Secret** for credentials such as database passwords and JWT signing keys. Kubernetes represents Secret data as base64 in the API. Protect access with RBAC and configure encryption at rest for sensitive deployments. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)

## Inspect live cluster state

The backend calls `AppsV1Api.create_namespaced_deployment` to provision the Deployment and uses `CoreV1Api` for namespace and Service creation. On each dashboard refresh it reads the Deployment and lists matching Pods in the context and namespace saved in PostgreSQL. It derives workload status from the Deployment's available replicas and the Pods' container states.

| Dashboard status | What the backend sees |
| --- | --- |
| Running | The Deployment has all desired updated replicas available. |
| Pending | The Deployment is still starting or has fewer available replicas than requested. |
| CrashLoopBackOff | A matching Pod has a container repeatedly exiting and waiting to restart. |
| Unknown | The deployment reference is missing, the Deployment is gone, or the cluster read failed. |

To compare the dashboard with Kubernetes directly, use the context and namespace shown on the workload card.

```powershell
$context = "kind-idp-cluster"
$ns = "YOUR_WORKLOAD_NAMESPACE"
kubectl --context $context -n $ns get deployments,pods --watch
```

For a disposable test service, you can trigger a crash by overriding the container command. The sequence below uses a separate terminal after the service is **Running**. The override exits with an error on each start, so Kubernetes eventually reports `CrashLoopBackOff`. Undo the change when finished.

```powershell
$name = "auth-service-demo"
$patch = '{"spec":{"template":{"spec":{"containers":[{"name":"auth-service-demo","command":["/bin/sh","-c","exit 1"]}]}}}}'
$patchFile = New-TemporaryFile
Set-Content -LiteralPath $patchFile.FullName -Value $patch -Encoding ascii
kubectl --context $context -n $ns patch "deployment/$name" --patch-file $patchFile.FullName
# After observing CrashLoopBackOff
kubectl --context $context -n $ns rollout undo "deployment/$name"
kubectl --context $context -n $ns rollout status "deployment/$name"
Remove-Item -LiteralPath $patchFile.FullName
```

## First Kubernetes concepts

Run `kubectl --context <context> -n <namespace> get deployments,replicasets,pods,services` with the context and namespace from the create response.

| Resource | Role in the generated workload |
| --- | --- |
| Pod | Runs the FastAPI container. Kubernetes uses `/health` on port `8000` to check readiness. |
| Deployment | Declares the image, Pod template, and desired replica count of one. It manages rollouts through ReplicaSets. |
| ReplicaSet | Creates and replaces Pods to maintain the desired replica count. Kubernetes creates it from the Deployment. |
| Service | Gives the workload a stable cluster-internal address and routes traffic to ready Pods with the matching `app` label. |

## Stage 12 monitoring

From the repository root, set the context to your local kind cluster. Apply once per cluster and again after monitoring configuration changes. The Prometheus service account needs cluster-wide Pod list/watch access.

```powershell
$context = "kind-idp-cluster"
kubectl --context $context apply -k monitoring
kubectl --context $context -n idp-monitoring rollout status deployment/monitoring
kubectl --context $context -n idp-monitoring port-forward deployment/monitoring 3000:3000 9090:9090
```

Keep the forward running. Open [Grafana](http://127.0.0.1:3000/d/idp-services/idp-services) or use **Grafana dashboard** on a catalog entry. Both tools listen on Pod loopback. Keep the forward local because viewing requires no login. History is temporary, retained for up to 24 hours and lost on container replacement.

Prometheus discovers running Pods in platform namespaces by label and scrapes each replica's metrics port every 15 seconds. The Service and Ingress expose only the application. Newly created services include instrumentation. For older services, merge the generated counter middleware, lifespan and prometheus-client dependency into the service repository, deploy the new image, then add the Pod template label `idp-monitoring: enabled` and named container port `metrics` (9100) to the live Deployment. The CI workflow updates only the image.

### Try an observability exercise

1. Check [Prometheus targets](http://127.0.0.1:9090/targets) for an **UP** replica. Wait for two scrapes before generating traffic.
2. Replace the hostname below with a running service. Send a successful request and a deliberate 404 every second.

```powershell
$base = "http://auth-service-demo.myplatform.local"
1..45 | ForEach-Object {
    curl.exe -sS -o NUL "$base/health"
    curl.exe -sS -o NUL "$base/missing"
    Start-Sleep -Seconds 1
}
```

3. Select the service in Grafana. Requests include errors and exclude Kubernetes health probes. Expect roughly half the traffic to appear as 4xx. A 5xx indicates a server failure. Rates average recent counter changes, so short bursts look smaller. A missing series differs from zero traffic. Check targets and reachable replicas first.
4. Scale the service to two replicas. Watch total resident memory and reachable replicas rise. CPU shows process time consumed per second in cores (0.5 means half a core). These panels sum Python process metrics across replicas and exclude node overhead. Run one Uvicorn worker per Pod.

## Backlog

1. **Plan database migrations before the schema evolves.** Startup currently creates missing tables. Configure the frontend API URL and backend CORS origin through environment settings if they need to differ from local defaults.
2. **Finish catalog CRUD.** Add list, detail, update, and delete flows. Define how renaming and deleting a service affect its artifacts and Kubernetes workload.
3. **Define artifact retention.** Return a download URL without exposing the server's absolute path and decide how generated files are retained and ignored by Git. One generated sample file is currently tracked.
4. **Add authenticated access to team applications through Traefik.** Give each app a team-specific hostname such as `payment-api.payments.myplatform.local`. Authenticate each request and check access to the owning team before forwarding it. Update NetworkPolicy to allow Traefik to reach the application port while keeping direct cross-team traffic blocked. Verify that members can open the URL and unrelated users are denied before showing links in the catalog. Until then, use **Connect locally** for port forwarding.

See [Service Generation API](service-generation-api.md) for the ZIP endpoints and [agent.md](agent.md) for contributor handoff notes.

### Stage 14 multi-tenancy roadmap

The current implementation supports trusted internal engineering teams. It needs further hardening before hosting mutually untrusted customers.

| Capability | Current implementation | Future improvement |
| --- | --- | --- |
| Authentication | Static personal tokens | OpenID Connect (OIDC) and OAuth 2.0 with a provider such as Keycloak |
| User management | Users configured in `.env` | Database-backed user management |
| Authorization | Administrator, developer and viewer roles | Custom permissions |
| Team membership | JSON field on each team | Dedicated membership table |
| Application names | Globally unique | Unique within each team |
| Resource allocation | Namespace quota ceilings | Capacity-aware allocation |
| Monitoring | Team-scoped IDP status and logs | Tenant-isolated Grafana access |
| Networking | Restricted ClusterIP services | Authenticated tenant ingress through Traefik, as described above |
| CI/CD | Trusted shared runner | Isolated runners and credentials |
| Team deletion | Guarded deletion of empty teams | Full application lifecycle management, including cleanup before team deletion |
| Auditing | Limited activity tracking | User activity and audit logs |

## Stage 13 - CPU autoscaling

For a fresh local kind cluster, install Metrics Server once. The second command bypasses kubelet certificate validation for local kind only. Use trusted kubelet certificates in production.

```powershell
kubectl --context kind-idp-cluster apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.8.0/components.yaml
if ($LASTEXITCODE -eq 0) {kubectl --context kind-idp-cluster -n kube-system patch deployment metrics-server --type=json -p '[{\"op\":\"add\",\"path\":\"/spec/template/spec/containers/0/args/-\",\"value\":\"--kubelet-insecure-tls\"}]'}
kubectl --context kind-idp-cluster -n kube-system rollout status deployment/metrics-server
kubectl --context kind-idp-cluster top nodes
```

Select **Enable Autoscaling** when creating a service or downloading its ZIP. For an existing service, select the checkbox on its card and save. The default range is 2 to 10 replicas with a 70% average CPU target. New containers request 200m CPU and 128Mi memory, with limits of 500m and 256Mi. The target corresponds to 140m CPU per replica. Older services without a CPU request get 200m on enable, triggering a rollout. Enabling on a stopped service starts it at the minimum.

The create and generate endpoints accept an optional field like `"autoscaling":{"min_replicas":2,"max_replicas":10,"target_cpu":70}`. The ZIP includes hpa.yaml when enabled. Use GET and PUT at `/services/{service_id}/autoscaling` to read and change the same settings. PUT `{"autoscaling":null}` to remove the platform HPA and keep the current count until you scale manually. The backend needs list, create, update and delete access to horizontalpodautoscalers and read/patch access to deployments.

Watch with `kubectl --context kind-idp-cluster -n <namespace> get hpa -w`. Initial metrics may be unknown. Generate sustained traffic through the service ingress, then stop and allow several minutes for scale-down. Check `kubectl top pods -n <namespace>` if CPU stays below target. CI only updates the image. Avoid reapplying the initial replica count over a running HPA.

## Stage 14 - Multi-tenant platform

One shared kind cluster hosts a namespace per team. An administrator can onboard teams from the dashboard. The backend creates the teams table on startup. Existing catalog rows stay in the administrator-only **Legacy services** view. New applications belong to a team through their stored cluster context and namespace. Service names remain globally unique for the catalog and GitHub organization.

### One-time platform setup

1. Set up the backend virtual environment, PostgreSQL, Docker and the shared kind cluster as above. Set KIND_CLUSTER_NAME in IDP-Backend/.env. Use a [kind release with NetworkPolicy support](https://github.com/kubernetes-sigs/kind/releases/tag/v0.24.0) or an equivalent policy-enforcing cluster network. Do not install another CNI over a running one.
2. From IDP-Backend run `venv/Scripts/python.exe verify_network.py` as the cluster operator. This creates two temporary namespaces and BusyBox pods, checks traffic before isolation, applies the production policy to one side, verifies allowed local traffic and blocked ingress and egress, then requests cleanup. If any check fails, keep provisioning disabled. After a pass set IDP_NETWORK_POLICY_VERIFIED=true. Repeat after network or cluster changes. This flag is an operator assertion.
3. Generate a separate token for each person with `venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))"`. Replace each placeholder below in the private backend .env. Use unique random tokens of at least 32 characters. Use Kubernetes usernames for people with direct cluster access. Never distribute the backend kubeconfig.

```dotenv
IDP_USERS={"operator":"<operator-token>","alice":"<alice-token>","bob":"<bob-token>"}
IDP_ADMINS=["operator"]
```

4. Restart FastAPI after configuration changes. The dashboard uses a personal token kept in session storage. Serve over HTTPS outside localhost. GitHub seeding runs when configured. Leave both GitHub settings empty for local-only deployment. Keep the privileged self-hosted runner and workflow edits restricted to platform operators. Kubernetes RBAC cannot contain a user with access to host Docker or an administrator kubeconfig.
5. Sign in as the operator, choose **Create Team**, enter a name, whole CPU cores and GiB, and assign at least one member. Use **Manage team** to replace memberships or budgets. Names are immutable. Removing a user from IDP_USERS revokes IDP access on restart. Also remove their memberships to revoke Kubernetes RoleBindings.

### Exercise tenant isolation

Create two teams with different members. Deploy from the first team. Switch to the second and verify that its catalog excludes the first application. The API accepts `Authorization: Bearer <personal-token>` and `X-Team: <name>` on service requests. GET /teams lists permitted teams. POST /teams and PUT /teams/{name} take the same body, for example

```json
{"name":"payments","cpu":4,"memory_gib":8,"members":{"alice":"developer","bob":"viewer"}}
```

- Viewers can read status, logs, scaling settings and environment variable names. Developers can also deploy, change scaling, write environment variables and generate scaffolds. Kubernetes Roles grant read access and developer scale and port-forward rights. The backend handles privileged writes. Neither Role grants Secrets access. Direct kubectl requires a separate authenticated Kubernetes identity.
- Each app uses its own Secret and a namespace-local workload ServiceAccount with token mounting disabled. Tenant apps are ClusterIP only. Use **Connect locally** with authorized credentials. Only local pods and monitoring scrapes on TCP 9100 can enter. Egress permits local pods and CoreDNS. Keep the shared Prometheus and Grafana endpoints operator-only.
- ResourceQuota caps aggregate CPU and memory requests and limits. LimitRange sets per-container defaults and maxima. With 4 cores and 8 GiB, eight default 500m/256Mi containers reach the CPU limit. A ninth replica can remain pending. Check ReplicaSet events and leave headroom for rolling updates. [Quotas cap consumption](https://kubernetes.io/docs/concepts/policy/resource-quotas/) and do not reserve capacity. Keep total budgets within allocatable resources after system overhead.
- DELETE /teams/{name}?confirm={name} requires an administrator. The UI requires typing the exact name. Deletion refuses tracked apps, common workloads, Secrets, PVCs and non-system ConfigMaps. It checks namespace ownership and UID. Use dedicated platform-managed namespaces only. Custom resources and other remaining contents are destroyed with the namespace. The catalog has no app removal flow yet, so populated teams cannot be retired through the dashboard alone. Archives and external repositories are retained.

Run the backend suite from IDP-Backend with `venv/Scripts/python.exe -m unittest discover -s tests`. The suite uses SQLite and mocked cluster clients. For a live check, adapt these commands to the teams and identities you created.

```powershell
kubectl --context kind-idp-cluster -n idp-team-payments describe quota budget
kubectl --context kind-idp-cluster -n idp-team-payments auth can-i list pods --as=alice
kubectl --context kind-idp-cluster -n idp-team-payments auth can-i get secrets --as=alice
kubectl --context kind-idp-cluster -n idp-team-analytics auth can-i list pods --as=alice
```

Expect yes, no and no for a developer assigned only to payments with no other grants.
