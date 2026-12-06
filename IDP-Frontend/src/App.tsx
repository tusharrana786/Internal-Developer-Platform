import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useCreateService } from "./hooks/useCreateService";
import { generateService, downloadServiceZip, listServices } from "./api/services";

function App() {
  const [serviceName, setServiceName] = useState("");
  const createServiceMutation = useCreateService();
  const queryClient = useQueryClient();
  const services = useQuery({
    queryKey: ["services"],
    queryFn: listServices,
    refetchInterval: 5000,
  });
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

    createServiceMutation.mutate(
      { name, runtime: "fastapi" },
      { onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["services"] }) },
    );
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
          Manifests applied for {createServiceMutation.data.name}.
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

      <section aria-labelledby="workloads-heading">
        <h2 id="workloads-heading">Service status</h2>
        {services.isPending && <p>Loading services…</p>}
        {services.isError && <p role="alert">Could not refresh service status.</p>}
        {services.data?.length === 0 && <p>No services yet.</p>}
        {services.data?.map((service) => (
          <article key={service.id} style={{ borderTop: "1px solid #ccc", paddingBlock: "0.75rem" }}>
            <strong>{service.name}</strong> · {service.status}
            {service.detail && <p>{service.detail}</p>}
            {service.context && service.namespace && (
              <div style={{ overflowWrap: "anywhere" }}>
                <small>{service.context} / {service.namespace}</small>
              </div>
            )}
            {service.status === "Running" && service.context && service.namespace && (
              <>
                <p>Run this command to open the Service locally:</p>
                <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                  {`kubectl --context=${service.context} -n ${service.namespace} port-forward service/${service.service_name} 8080:8000`}
                </pre>
                <a href="http://127.0.0.1:8080/health">Open forwarded health endpoint</a>
              </>
            )}
          </article>
        ))}
      </section>
    </div>
  );
}

export default App;
