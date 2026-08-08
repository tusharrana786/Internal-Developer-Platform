import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useCreateService } from "./hooks/useCreateService";
import { generateService, downloadServiceZip } from "./api/services";

function App() {
  const [serviceName, setServiceName] = useState("");
  const createServiceMutation = useCreateService();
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
        Create Service
      </button>

      <button
        type="button"
        onClick={handleGenerateService}
        disabled={generateServiceMutation.status === "pending" || !serviceName.trim()}
      >
        Generate & Download ZIP
      </button>

      {createServiceMutation.isError && (
        <div style={{ color: "#b00020" }}>
          Create service failed.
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