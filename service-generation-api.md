# Service Generation API

The backend can deploy a FastAPI service to local Kubernetes or generate its scaffold as a standalone ZIP.

## Create a Kubernetes workload

Send `POST /services` with `{"name":"my-service","runtime":"fastapi"}`. The backend builds the image, loads it into kind, creates the namespace, Deployment, and Service through the Python Kubernetes client, and commits the catalog entry with its workload reference.

The response includes the catalog fields `id`, `name`, and `runtime`, plus the Kubernetes `context`, `namespace`, `deployment_name`, `service_name`, and `image`, with an initial `status` of `Pending`. Call `GET /services` for the catalog with live status (`Pending`, `Running`, `CrashLoopBackOff`, or `Unknown`) and an optional diagnostic `detail`. Once the status is `Running`, use the workload coordinates to forward the ClusterIP Service to localhost.

```powershell
kubectl --context <context> -n <namespace> port-forward service/<service_name> 8080:8000
```

While the command runs, open `http://127.0.0.1:8080/health`. The API returns `409` for duplicate names, `422` for invalid requests, and `503` when provisioning fails.

## 1. Generate Service

- **Method:** `POST`
- **Path:** `/services/generate`
- **Content-Type:** `application/json`

### Request Body

```json
{
  "name": "my-service",
  "runtime": "python"
}
```

### Response

```json
{
  "service_name": "my-service",
  "download_url": "/services/download/my-service",
  "zip_path": "<absolute backend directory>/generated/my-service.zip"
}
```

### Notes

- `name` is used as the generated service folder name and ZIP filename. It must start with a lowercase letter, contain only lowercase ASCII letters, digits, or hyphens, end with a letter or digit, and be at most 63 characters. Windows reserved device names are rejected. Invalid names return `422`.
- Generating an existing name replaces the five scaffold files and publishes a complete replacement ZIP. Other files in that service folder are preserved and excluded from the ZIP.
- `runtime` is currently accepted but not used for conditional generation in the current implementation.
- The backend writes the service folder and ZIP under `IDP-Backend/generated/`. The current `zip_path` field contains a server-local absolute path. Clients can download the archive through `download_url`.

## 2. Download Generated ZIP

- **Method:** `GET`
- **Path:** `/services/download/{service_name}`

### Example

```bash
curl http://localhost:8000/services/download/my-service -o my-service.zip
```

### Success

- Returns the ZIP archive with media type `application/zip`.

### Failure

- Returns `404` if the requested generated ZIP does not exist.
- Returns `422` if the path parameter reaches the route with an invalid name.

## 3. Integration Notes

- Use the generated `download_url` from the `/services/generate` response to download the ZIP.
- If the frontend is running separately, ensure CORS is configured for `http://localhost:5173`.
- The generated service structure includes `main.py`, `requirements.txt`, `Dockerfile`, `deployment.yaml`, and `service.yaml`.

## 4. Frontend Integration

- The frontend should allow the user to enter a `service name` before creating or generating a service.
- On `Generate & Download ZIP`, the frontend sends a `POST` to `/services/generate` with a payload like:

```json
{
  "name": "my-service",
  "runtime": "python"
}
```

- After the `/services/generate` response returns successfully, the frontend should request `/services/download/{service_name}` and save the received ZIP as `{service_name}.zip`.
- The frontend should disable the generate button while the mutation is pending and show success or error feedback based on the request status.
