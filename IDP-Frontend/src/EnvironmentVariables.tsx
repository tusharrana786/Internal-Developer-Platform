import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { listEnvironmentVariables, saveEnvironmentVariable, type TrackedService } from "./api/services";

function EnvironmentForm({ service }: { service: TrackedService }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const queryClient = useQueryClient();
  const queryKey = ["environment-variables", service.id];
  const variables = useQuery({
    queryKey,
    queryFn: ({ signal }) => listEnvironmentVariables(service.id, signal),
    retry: false,
  });

  return (
    <>
      {variables.isPending && <p role="status">Loading variable names…</p>}
      {variables.isError && <p className="notice error" role="alert">Could not load variable names.</p>}
      {variables.data?.length === 0 && <p>No environment variables saved.</p>}
      {!!variables.data?.length && (
        <ul aria-label="Saved variable names">
          {variables.data.map((name) => <li key={name}><code>{name}</code></li>)}
        </ul>
      )}
      <form className="environment-form" autoComplete="off" onSubmit={async (event) => {
        event.preventDefault();
        if (saving) return;
        const form = event.currentTarget;
        const fields = new FormData(form);
        const name = String(fields.get("name"));
        const value = String(fields.get("value"));
        setSaving(true);
        setError("");
        setMessage("");
        try {
          const names = await saveEnvironmentVariable(service.id, name, value);
          await queryClient.cancelQueries({ queryKey });
          queryClient.setQueryData(queryKey, names);
          void queryClient.invalidateQueries({ queryKey: ["services"] });
          form.reset();
          setMessage(`${name} saved. Kubernetes will roll out the updated Deployment.`);
        } catch (error) {
          const detail = isAxiosError<{ detail?: unknown }>(error) ? error.response?.data.detail : undefined;
          setError(typeof detail === "string" ? detail : "Could not save the variable.");
        } finally {
          setSaving(false);
        }
      }}>
        <div>
          <label htmlFor="environment-name">Variable name</label>
          <input id="environment-name" name="name" required maxLength={253} pattern="[A-Za-z_][A-Za-z0-9_]*"
            list="environment-names" placeholder="e.g. DATABASE_URL" spellCheck={false} disabled={saving} />
          <datalist id="environment-names">
            {Array.from(new Set(["DATABASE_URL", "JWT_SECRET", ...(variables.data ?? [])])).map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        </div>
        <div>
          <label htmlFor="environment-value">Value</label>
          <input id="environment-value" name="value" type="password" autoComplete="new-password" disabled={saving} />
        </div>
        <button className="button primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save variable"}</button>
      </form>
      {error && <p className="notice error" role="alert">{error}</p>}
      {message && <p className="notice success" role="status">{message}</p>}
    </>
  );
}

export function EnvironmentVariables({ services, loading, failed }: {
  services: TrackedService[];
  loading: boolean;
  failed: boolean;
}) {
  const [selectedId, setSelectedId] = useState<number>();
  const workloads = services.filter((service) => service.context && service.namespace);
  const selected = workloads.find((service) => service.id === selectedId) ?? workloads[0];

  return (
    <>
      <header className="page-header">
        <h1>Environment Variables</h1>
        <p>Store a service’s environment variables in a Kubernetes Secret.</p>
      </header>
      <section className="panel create-panel">
        {loading && <p role="status">Loading services…</p>}
        {failed && <p className="notice error" role="alert">Could not refresh services.</p>}
        {!loading && !failed && !selected && <p>Deploy a service to configure its environment variables.</p>}
        {selected && (
          <>
            <label htmlFor="environment-service">Service</label>
            <select id="environment-service" value={selected.id} onChange={(event) => setSelectedId(Number(event.target.value))}>
              {workloads.map((service) => <option key={service.id} value={service.id}>{service.name}</option>)}
            </select>
            <EnvironmentForm key={selected.id} service={selected} />
          </>
        )}
      </section>
    </>
  );
}
