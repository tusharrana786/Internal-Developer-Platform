import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useCreateService } from "./hooks/useCreateService";
import { downloadServiceZip, generateService, listServices, type TrackedService } from "./api/services";
import "./App.css";

const statuses = ["Running", "Pending", "CrashLoopBackOff", "Unknown"] as const;
type Status = TrackedService["status"];

function ServiceRow({ service }: { service: TrackedService }) {
  const [copyFeedback, setCopyFeedback] = useState("");
  const command = service.context && service.namespace
    ? `kubectl --context=${service.context} -n ${service.namespace} port-forward service/${service.service_name} 8080:8000`
    : null;

  const copyCommand = async () => {
    if (!command) return;
    try {
      await navigator.clipboard.writeText(command);
      setCopyFeedback("Copied");
    } catch {
      setCopyFeedback("Select the command to copy it manually.");
    }
  };

  return (
    <li className="workload-row">
      <div className="workload-grid">
        <div className="workload-name">
          <span className="tile-icon layers" aria-hidden="true" />
          <div>
            <h3>{service.name}</h3>
            {service.detail && <p className="workload-detail">{service.detail}</p>}
          </div>
        </div>
        <div className="workload-location">
          {service.context && service.namespace ? (
            <><span>{service.context}</span><code>{service.namespace}</code></>
          ) : <span>Cluster unavailable</span>}
        </div>
        <div><span className="status-pill" data-status={service.status}>{service.status}</span></div>
      </div>
      {service.status === "Running" && command && (
        <details className="connection">
          <summary>Connect locally</summary>
          <p>Keep this command running, then open the health endpoint.</p>
          <div className="command">
            <code>{command}</code>
            <button className="button secondary compact" type="button" onClick={() => void copyCommand()}>
              Copy
            </button>
          </div>
          <div className="connection-actions">
            <a href="http://127.0.0.1:8080/health">Open health endpoint <span aria-hidden="true">↗</span></a>
            <span role="status">{copyFeedback}</span>
          </div>
        </details>
      )}
    </li>
  );
}

function App() {
  const [serviceName, setServiceName] = useState("");
  const [filter, setFilter] = useState<Status | "all">("all");
  const createService = useCreateService();
  const queryClient = useQueryClient();
  const services = useQuery({
    queryKey: ["services"],
    queryFn: listServices,
    refetchInterval: 5000,
  });
  const generateServiceZip = useMutation({
    mutationFn: generateService,
    onSuccess: async (data) => {
      await downloadServiceZip(data.service_name);
    },
  });

  const name = serviceName.trim();
  const errorDetail = isAxiosError<{ detail?: unknown }>(createService.error)
    ? createService.error.response?.data.detail
    : undefined;
  const workloads = services.data ?? [];
  const visibleWorkloads = filter === "all" ? workloads : workloads.filter((service) => service.status === filter);

  return (
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="#main">
          <span className="brand-mark layers" aria-hidden="true" />
          <span>Developer Platform<small>Local workspace</small></span>
        </a>
        <nav aria-label="Dashboard sections">
          <a href="#workloads"><span aria-hidden="true">▤</span> Service catalog</a>
          <a href="#create-service"><span aria-hidden="true">＋</span> Create service</a>
        </nav>
        <div className="sidebar-footer"><span className="environment-dot" aria-hidden="true" /> Local Kubernetes · kind</div>
      </aside>

      <main id="main" className="workspace">
        <header className="page-header">
          <h1>Service dashboard</h1>
          <p>Deploy FastAPI services and monitor their workloads in Kubernetes.</p>
        </header>

        <div className="status-overview" aria-label="Workload status overview">
          {statuses.map((status) => (
            <button
              key={status}
              className="metric"
              type="button"
              aria-pressed={filter === status}
              disabled={!services.data}
              onClick={() => setFilter(filter === status ? "all" : status)}
            >
              <span className="metric-label"><span className="status-dot" data-status={status} />{status}</span>
              <strong>{services.data ? workloads.filter((service) => service.status === status).length : "—"}</strong>
            </button>
          ))}
        </div>

        <section id="create-service" className="panel create-panel" aria-labelledby="create-heading">
          <div className="panel-heading">
            <span className="tile-icon plus-icon" aria-hidden="true">+</span>
            <div>
              <h2 id="create-heading">Create a service</h2>
              <p>Deploy a FastAPI scaffold or download it as a ZIP.</p>
            </div>
          </div>
          <form onSubmit={(event) => {
            event.preventDefault();
            if (!name || createService.isPending) return;
            createService.mutate(
              { name, runtime: "fastapi" },
              { onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["services"] }) },
            );
          }}>
            <label htmlFor="service-name">Service name</label>
            <div className="form-actions">
              <input
                id="service-name"
                type="text"
                value={serviceName}
                onChange={(event) => setServiceName(event.target.value)}
                placeholder="e.g. auth-service"
                autoComplete="off"
                spellCheck={false}
              />
              <button className="button primary" type="submit" disabled={createService.isPending || !name}>
                {createService.isPending ? "Deploying…" : "Create Service"}
              </button>
              <button
                className="button secondary"
                type="button"
                disabled={generateServiceZip.isPending || !name}
                onClick={() => generateServiceZip.mutate({ name, runtime: "python" })}
              >
                {generateServiceZip.isPending ? "Preparing ZIP…" : "Download ZIP"}
              </button>
            </div>
            {createService.isError && (
              <p className="notice error" role="alert">
                {typeof errorDetail === "string" ? errorDetail : Array.isArray(errorDetail)
                  ? "Use up to 63 lowercase letters, digits, or hyphens. Start with a letter and end with a letter or digit."
                  : "Could not create the service."}
              </p>
            )}
            {createService.isSuccess && (
              <p className="notice success" role="status">Manifests applied for {createService.data.name}.</p>
            )}
            {generateServiceZip.isError && <p className="notice error" role="alert">Could not download the scaffold.</p>}
            {generateServiceZip.isSuccess && (
              <p className="notice success" role="status">Download started for {generateServiceZip.data.service_name}.zip.</p>
            )}
          </form>
        </section>

        <section id="workloads" className="panel catalog" aria-labelledby="workloads-heading">
          <header className="catalog-header">
            <div>
              <h2 id="workloads-heading">Service catalog</h2>
              <p>{services.data ? `${workloads.length} ${workloads.length === 1 ? "service" : "services"} · ` : ""}Refreshes every 5 seconds while active</p>
            </div>
            <div className="catalog-actions">
              <select aria-label="Filter by workload status" value={filter} onChange={(event) => setFilter(event.target.value as Status | "all")}>
                <option value="all">All statuses</option>
                {statuses.map((status) => <option key={status}>{status}</option>)}
              </select>
              <button className="button secondary compact" type="button" disabled={services.isFetching} onClick={() => void services.refetch()}>
                Refresh
              </button>
            </div>
          </header>
          {services.isPending && <p className="catalog-message" role="status">Loading services…</p>}
          {services.isError && <p className="catalog-message error" role="alert">Could not refresh service status.</p>}
          {services.data && visibleWorkloads.length === 0 && (
            <div className="empty-state">
              <span className="tile-icon layers" aria-hidden="true" />
              <h3>{workloads.length ? "No matching services" : "No services yet"}</h3>
              {workloads.length
                ? <button className="button secondary compact" type="button" onClick={() => setFilter("all")}>Clear filter</button>
                : <p>Create a service to see its deployment status here.</p>}
            </div>
          )}
          {visibleWorkloads.length > 0 && (
            <>
              <div className="workload-grid column-labels" aria-hidden="true"><span>Service</span><span>Cluster / namespace</span><span>Status</span></div>
              <ul className="workload-list">
                {visibleWorkloads.map((service) => <ServiceRow key={service.id} service={service} />)}
              </ul>
            </>
          )}
        </section>
      </main>
    </div>
  );
}

export default App;
