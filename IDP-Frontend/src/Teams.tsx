import { useState } from "react";
import { isAxiosError } from "axios";
import { useQuery } from "@tanstack/react-query";
import { axiosInstance as api } from "./api/axiosInstance";
import App from "./App";
import "./teams.css";

type Team = {
  name: string; namespace: string; cpu: number; memory_gib: number;
  role: string; members: Record<string, string>;
};
type Session = { user: string; admin: boolean; users: string[]; teams: Team[] };

function switchTeam(name: string) {
  sessionStorage.setItem("team", name);
  history.replaceState(null, "", location.pathname + location.search);
  location.reload();
}

function TeamForm({ team, users }: { team?: Team; users: string[] }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(data: FormData, remove: boolean) {
    const name = String(data.get("name"));
    if (remove && prompt(`Delete namespace ${team?.namespace} and all its contents? Type ${name} to confirm.`) !== name) return;
    const members = Object.fromEntries(users.map(user => [user, data.get("user:" + user)]).filter(pair => pair[1]));
    if (!remove && !Object.keys(members).length) return setError("Assign at least one member.");
    const spec = { name, cpu: Number(data.get("cpu")), memory_gib: Number(data.get("memory")), members };
    setBusy(true);
    try {
      if (remove) await api.delete("/teams/" + name, { params: { confirm: name } });
      else if (team) await api.put("/teams/" + name, spec);
      else await api.post("/teams", spec);
      switchTeam(remove ? "" : name);
    } catch (err) {
      const detail = isAxiosError(err) && err.response?.data?.detail;
      setError(typeof detail === "string" ? detail : "Check team settings and API connectivity.");
      setBusy(false);
    }
  }
  return <form className="team-form" onSubmit={event => {
    event.preventDefault();
    void submit(new FormData(event.currentTarget), false);
  }}>
    <h2>{team ? "Manage team" : "Create Team"}</h2>
    <label>Team name<input name="name" required readOnly={!!team} defaultValue={team?.name}
      maxLength={50} pattern="[a-z]([a-z0-9\-]*[a-z0-9])?" placeholder="payments" /></label>
    <label>CPU quota (cores)<input name="cpu" type="number" min="1" required defaultValue={team?.cpu ?? 4} /></label>
    <label>Memory quota (GiB)<input name="memory" type="number" min="1" required defaultValue={team?.memory_gib ?? 8} /></label>
    <h3>Team members</h3>
    <p>{users.length
      ? "Assign at least one member. Platform administrators already have access to every team."
      : "Add a non-admin user to IDP_USERS and restart the backend to assign a member."}</p>
    {users.map(user => <label key={user}>{user}
      <select name={"user:" + user} defaultValue={team?.members[user] ?? ""}>
        <option value="">No assignment</option><option value="developer">Developer</option><option value="viewer">Viewer</option>
      </select>
    </label>)}
    {error && <p role="alert">{error}</p>}
    <button className="button primary" disabled={busy || !users.length}>{team ? "Save changes" : "Create Team"}</button>
    {team && <button className="button secondary" type="button" disabled={busy}
      onClick={e => void submit(new FormData(e.currentTarget.form!), true)}>Delete team</button>}
  </form>;
}

export default function Teams() {
  const [mode, setMode] = useState("");
  const token = sessionStorage.getItem("token");
  const { data, isError } = useQuery({
    queryKey: ["teams"], enabled: !!token, retry: false,
    queryFn: async () => (await api.get<Session>("/teams")).data,
  });
  if (!token || isError) return <form className="team-form" onSubmit={event => {
    event.preventDefault();
    sessionStorage.removeItem("team"); sessionStorage.removeItem("token");
    sessionStorage.setItem("token", String(new FormData(event.currentTarget).get("token")));
    location.reload();
  }}>
    <h1>Developer Platform</h1>
    <label>Personal access token<input name="token" type="password" required /></label>
    {isError && <p role="alert">Unable to sign in. Check your token and API connection.</p>}
    <button className="button primary">Sign in</button>
  </form>;
  if (!data) return <p>Loading teams…</p>;
  const selected = sessionStorage.getItem("team");
  const team = data.teams.find(t => t.name === selected);
  const legacy = selected === "_legacy" && data.admin;
  return <>
    <div className="team-bar">
      <strong>{data.user}</strong>
      <select aria-label="Active team" value={team?.name ?? (legacy ? "_legacy" : "")} onChange={e => switchTeam(e.target.value)}>
        <option value="">Choose team</option>
        {data.teams.map(t => <option key={t.name}>{t.name}</option>)}
        {data.admin && <option value="_legacy">Legacy services</option>}
      </select>
      {team && <span>{team.role} · {team.cpu} cores · {team.memory_gib} GiB</span>}
      {data.admin && (mode ? <button onClick={() => setMode("")}>Cancel</button> : <>
        <button onClick={() => setMode("create")}>Create Team</button>
        {team && <button onClick={() => setMode("manage")}>Manage team</button>}
      </>)}
      <button onClick={() => { sessionStorage.removeItem("team"); sessionStorage.removeItem("token"); location.reload(); }}>Sign out</button>
    </div>
    {mode && data.admin ? <TeamForm users={data.users} team={mode === "manage" ? team : undefined} />
      : team || legacy ? <App viewer={team?.role === "viewer"} legacy={legacy} />
      : <div className="team-form"><h2>{data.teams.length ? "Choose a team to view its services" : "No teams assigned"}</h2>
        <p>{data.admin ? "Use Create Team to provision a namespace and assign access." : "Your platform administrator manages memberships."}</p></div>}
  </>;
}
