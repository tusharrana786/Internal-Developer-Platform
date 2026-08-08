# Service Generation API

This document describes the new backend API endpoints used to generate a FastAPI service and download the resulting ZIP archive.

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
  "zip_path": "generated/my-service.zip"
}
```

### Notes

- `name` is used as the generated service folder name and ZIP filename.
- `runtime` is currently accepted but not used for conditional generation in the current implementation.
- The ZIP is created under the repository root in `generated/`.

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
