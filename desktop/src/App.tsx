import { useCallback, useEffect, useState } from "react";
import { api, useLive, type ActivityEvent, type Status } from "./api";
import Inspector from "./components/Inspector";
import { ActivityIcon, FolderIcon, MapIcon, OverviewIcon, SearchIcon, SettingsIcon } from "./components/Icons";
import ActivityPage from "./pages/Activity";
import FoldersPage from "./pages/Folders";
import MapPage from "./pages/MapPage";
import Overview from "./pages/Overview";
import SearchPage from "./pages/Search";
import SettingsPage from "./pages/Settings";

type PageId = "map" | "overview" | "folders" | "search" | "activity" | "settings";

const NAV: { id: PageId; label: string; Icon: typeof MapIcon }[] = [
  { id: "map", label: "Map", Icon: MapIcon },
  { id: "overview", label: "Overview", Icon: OverviewIcon },
  { id: "folders", label: "Folders", Icon: FolderIcon },
  { id: "search", label: "Search", Icon: SearchIcon },
  { id: "activity", label: "Activity", Icon: ActivityIcon },
  { id: "settings", label: "Settings", Icon: SettingsIcon },
];

const STATE_TEXT: Record<Status["state"], string> = {
  idle: "Watching for changes",
  processing: "Reading new files",
  clustering: "Grouping by meaning",
  organizing: "Moving files",
};

export default function App() {
  const [page, setPage] = useState<PageId>("map");
  const [selected, setSelected] = useState<number | null>(null);
  const [version, setVersion] = useState(0);         // bumps when the backend changes the layout
  const [status, setStatus] = useState<Status | null>(null);
  const [feed, setFeed] = useState<ActivityEvent[]>([]);
  const [toast, setToast] = useState<string | null>(null);

  const refreshStatus = useCallback(() => {
    api.status().then(setStatus).catch(() => setStatus(null));
  }, []);

  useEffect(() => {
    refreshStatus();
  }, [refreshStatus, version]);

  const connected = useLive((m) => {
    if (m.type === "graph_changed") setVersion((v) => v + 1);
    if (m.type === "status") setStatus((s) => (s ? { ...s, state: m.state } : s));
    if (m.type === "hello") refreshStatus();
    if (m.type === "activity") {
      setFeed((f) => [m.event, ...f].slice(0, 200));
      if (m.event.kind === "user_move" || m.event.kind === "organized" || m.event.kind === "error") {
        setToast(m.event.message);
      }
    }
  });

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 4500);
    return () => window.clearTimeout(t);
  }, [toast]);

  const select = (id: number | null) => setSelected(id);
  const bump = () => setVersion((v) => v + 1);

  return (
    <div className="shell">
      <nav className="rail" aria-label="Main">
        <div className="brand" title="Semantic Entropy File System">
          <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden>
            <circle cx="7" cy="8" r="3" fill="#3D6FD8" />
            <circle cx="18" cy="7" r="2.4" fill="#C9772F" />
            <circle cx="15" cy="18" r="3.4" fill="#23927A" />
            <circle cx="6" cy="18" r="1.6" fill="#8C98A6" />
          </svg>
          <span>SEFS</span>
        </div>
        <ul>
          {NAV.map(({ id, label, Icon }) => (
            <li key={id}>
              <button className={page === id ? "nav active" : "nav"} aria-current={page === id ? "page" : undefined}
                onClick={() => setPage(id)}>
                <Icon />
                <span>{label}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="rail-foot">
          <span className={`dot ${connected ? (status?.state === "idle" ? "ok" : "busy") : "off"}`} />
          <span>{connected ? STATE_TEXT[status?.state ?? "idle"] : "Backend not running"}</span>
        </div>
      </nav>

      <main className={selected !== null ? "main with-inspector" : "main"}>
        {!connected && !status ? (
          <Offline />
        ) : page === "map" ? (
          <MapPage version={version} selected={selected} onSelect={select} status={status} />
        ) : page === "overview" ? (
          <Overview version={version} status={status} feed={feed} onSelect={select} onChanged={bump} />
        ) : page === "folders" ? (
          <FoldersPage version={version} onSelect={select} onChanged={bump} />
        ) : page === "search" ? (
          <SearchPage onSelect={select} />
        ) : page === "activity" ? (
          <ActivityPage version={version} live={feed} onSelect={select} />
        ) : (
          <SettingsPage status={status} onChanged={bump} />
        )}
      </main>

      {selected !== null && (
        <Inspector fileId={selected} version={version} onClose={() => select(null)} onSelect={select} onChanged={bump} />
      )}

      <div className="toast" role="status" aria-live="polite">{toast && <p>{toast}</p>}</div>
    </div>
  );
}

function Offline() {
  return (
    <section className="page narrow">
      <h1>Can't reach the SEFS engine</h1>
      <p className="lede">
        The desktop app starts it for you. If you are running the interface on its own, start the backend in
        another terminal:
      </p>
      <pre className="code">python -m sefs serve --root D:\SEFS_Workspace</pre>
      <p className="muted">This page reconnects by itself as soon as the engine is up.</p>
    </section>
  );
}
