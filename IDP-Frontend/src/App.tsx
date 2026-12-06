import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useCreateService } from "./hooks/useCreateService";
import { generateService, downloadServiceZip } from "./api/services";

function App() {
  const [serviceName, setServiceName] = useState("");
  const createServiceMutation = useCreateService();
  const createError = createServiceMutation.error;
  const createErrorDetail = isAxiosError<{ detail?: unknown }>(createError)
    ? createError.response?.data.detail
    : undefined;
  const generateServiceMutation = useMutation({
    mutationFn: generateService,
    onSuccess: async (data) => {
      await downloadServiceZip(data.service_name);
    },
  });

  const handleCreateService = () => {
    const name = serviceName.trim();
    if (!name) return;

    createServiceMutation.mutate({
      name,
      runtime: "fastapi",
    });
  };

  const handleGenerateService = () => {
    const name = serviceName.trim();
    if (!name) return;

    generateServiceMutation.mutate({
      name,
      runtime: "python",
    });
  };

  return (
    <div style={{ maxWidth: 420, margin: "2rem auto", display: "grid", gap: "1rem" }}>
      <label style={{ display: "grid", gap: "0.5rem" }}>
        Service name
        <input
          type="text"
          value={serviceName}
          onChange={(event) => setServiceName(event.target.value)}
          placeholder="my-service"
          style={{ width: "100%", padding: "0.75rem", fontSize: "1rem" }}
        />
      </label>

      <button
        type="button"
        onClick={handleCreateService}
        disabled={createServiceMutation.status === "pending" || !serviceName.trim()}
      >
        {createServiceMutation.isPending ? "Deploying to Kubernetes…" : "Create Service"}
      </button>

      <button
        type="button"
        onClick={handleGenerateService}
        disabled={generateServiceMutation.status === "pending" || !serviceName.trim()}
      >
        Generate & Download ZIP
      </button>

      {createServiceMutation.isError && (
        <div role="alert" style={{ color: "#b00020" }}>
          {typeof createErrorDetail === "string"
            ? createErrorDetail
            : Array.isArray(createErrorDetail)
              ? "Use a name of up to 63 lowercase letters, digits, or hyphens. Start with a letter and end with a letter or digit."
              : "Create service failed."}
        </div>
      )}

      {createServiceMutation.isSuccess && (
        <div role="status" style={{ color: "#1b5e20" }}>
          {createServiceMutation.data.name} is ready in Kubernetes.
          <p>Run this command to open the Service locally:</p>
          <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
            { `kubectl --context=${createServiceMutation.data.context} -n ${createServiceMutation.data.namespace} port-forward service/${createServiceMutation.data.service_name} 8080:8000` }
          </pre>
          <a href="http://127.0.0.1:8080/health">Open forwarded health endpoint</a>
        </div>
      )}

      {generateServiceMutation.isError && (
        <div style={{ color: "#b00020" }}>
          Generate service failed.
        </div>
      )}

      {generateServiceMutation.isSuccess && (
        <div style={{ color: "#1b5e20" }}>
          Download started for {generateServiceMutation.data.service_name}.zip
        </div>
      )}
    </div>
  );
}

export default App;
