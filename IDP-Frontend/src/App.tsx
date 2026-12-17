import { useId, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useCreateService } from "./hooks/useCreateService";
import { EnvironmentVariables } from "./EnvironmentVariables";
import { downloadServiceZip, generateService, getServiceLogs, listServices, scaleService, type TrackedService } from "./api/services";
import "./App.css";

const statuses = ["Running", "Pending", "CrashLoopBackOff", "Unknown"] as const;
type Status = TrackedService["status"];

const environmentHash = "#environment-variables";
const subscribeToHash = (listener: () => void) => {
  window.addEventListener("hashchange", listener);
  return () => window.removeEventListener("hashchange", listener);
};
const getHash = () => window.location.hash;

function ServiceScale({ service }: { service: TrackedService }) {
  const [draft, setDraft] = useState<string | null>(null);
  const inputId = useId();
  const queryClient = useQueryClient();
  const scale = useMutation({
    mutationFn: (replicas: number) => scaleService(service.id, replicas),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["services"] });
      setDraft(null);
    },
  });
  const detail = isAxiosError<{ detail?: unknown }>(scale.error)
    ? scale.error.response?.data.detail
    : undefined;
  const value = draft ?? String(service.desired_replicas ?? "");
  const replicas = Number(value);

  return (
    <form className="service-scale" onSubmit={(event) => {
      event.preventDefault();
      if (!value || scale.isPending || !Number.isInteger(replicas) || replicas < 0 || replicas > 2147483647) return;
      scale.mutate(replicas);
    }}>
      {service.desired_replicas !== null && (
        <p>{service.available_replicas} available / {service.desired_replicas} desired</p>
      )}
      <div className="scale-actions">
        <label htmlFor={inputId}>Replicas</label>
        <input id={inputId} type="number" min={0} max={2147483647} step={1} required
          value={value} disabled={scale.isPending} onChange={(event) => {
            setDraft(event.target.value);
            scale.reset();
          }} />
        <button className="button secondary compact" type="submit" disabled={scale.isPending || !value}>
          {scale.isPending ? "Scaling…" : "Scale Service"}
        </button>
      </div>
      {scale.isError && (
        <p className="notice error" role="alert">{typeof detail === "string" ? detail : "Could not scale the service."}</p>
      )}
      {scale.isSuccess && <p className="notice success" role="status">Desired replicas set to {scale.data.replicas}.</p>}
    </form>
  );
}

function ServiceLogs({ service }: { service: TrackedService }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const logs = useQuery({
    queryKey: ["service-logs", service.id],
    queryFn: ({ signal }) => getServiceLogs(service.id, signal),
    enabled: open,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const detail = isAxiosError<{ detail?: string }>(logs.error)
    ? logs.error.response?.data.detail
    : undefined;

  return (
    <div className="service-logs">
      <button className="button secondary compact" type="button" aria-expanded={open}
        aria-controls={panelId} onClick={() => setOpen(!open)}>
        {open ? "Hide Logs" : "View Logs"}
      </button>
      <section id={panelId} aria-label={`${service.name} logs`} hidden={!open}>
        {open && (
          <>
            <div className="log-toolbar">
              <p>Up to 200 recent lines per container</p>
              <button className="button secondary compact" type="button" disabled={logs.isFetching}
                onClick={() => void logs.refetch()}>
                Refresh Logs
              </button>
            </div>
            {logs.isFetching && <p role="status">Reading Kubernetes logs…</p>}
            {logs.isError && <p className="notice error" role="alert">{detail ?? "Could not load service logs."}</p>}
            {logs.isSuccess && logs.data.length === 0 && <p>No matching pods found.</p>}
            {logs.data?.map((entry) => (
              <div className="container-log" key={`${entry.pod}/${entry.container}`}>
                <h4>{entry.pod} / {entry.container}{entry.previous ? " (previous instance)" : ""}</h4>
                {entry.logs
                  ? <pre tabIndex={0} aria-label={`Logs for ${entry.pod} / ${entry.container}`}>{entry.logs}</pre>
                  : <p>{entry.detail ?? "This container has not written any logs."}</p>}
              </div>
            ))}
          </>
        )}
      </section>
    </div>
  );
}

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
      {service.url && <a href={`${service.url}/health`}>{new URL(service.url).hostname}/health</a>}
      {service.repository_url && <p><a href={service.repository_url}>GitHub repository</a></p>}
      {service.namespace && (
        <p><a href={`http://127.0.0.1:3000/d/idp-services/idp-services?var-service=${encodeURIComponent(service.name)}`} target="_blank" rel="noreferrer">Grafana dashboard ↗</a></p>
      )}
      {command && <ServiceScale service={service} />}
      {command && <ServiceLogs service={service} />}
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
  const showEnvironment = useSyncExternalStore(subscribeToHash, getHash) === environmentHash;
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
          <a href="#workloads" aria-current={showEnvironment ? undefined : "page"}><span aria-hidden="true">▤</span> Service catalog</a>
          <a href="#create-service"><span aria-hidden="true">＋</span> Create service</a>
          <a href={environmentHash} aria-current={showEnvironment ? "page" : undefined}>Environment Variables</a>
        </nav>
        <div className="sidebar-footer"><span className="environment-dot" aria-hidden="true" /> Local Kubernetes · kind</div>
      </aside>

      <main id="main" className="workspace">
        {showEnvironment ? (
          <EnvironmentVariables services={workloads} loading={services.isPending} failed={services.isError} />
        ) : (
          <>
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
              <p className="notice success" role="status">Created {createService.data.name}. <a href={createService.data.repository_url}>Open GitHub repository</a></p>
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
          </>
        )}
      </main>
    </div>
  );
}

export default App;
