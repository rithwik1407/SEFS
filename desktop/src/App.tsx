import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, useLive, type ActivityEvent, type Status } from "./api";
import DropOverlay from "./components/DropOverlay";
import {
  ActivityIcon, FolderIcon, MapIcon, MoonIcon, OverviewIcon, SearchIcon, SettingsIcon, SunIcon, UploadIcon,
} from "./components/Icons";
import Inspector from "./components/Inspector";
import ActivityPage from "./pages/Activity";
import AddFiles from "./pages/AddFiles";
import FoldersPage from "./pages/Folders";
import MapPage from "./pages/MapPage";
import Overview from "./pages/Overview";
import SearchPage from "./pages/Search";
import SettingsPage from "./pages/Settings";
import { useTheme } from "./theme";
import { useUploads } from "./uploads";

export type PageId = "map" | "overview" | "add" | "folders" | "search" | "activity" | "settings";

const NAV: { id: PageId; label: string; Icon: typeof MapIcon }[] = [
  { id: "map", label: "Map", Icon: MapIcon },
  { id: "overview", label: "Overview", Icon: OverviewIcon },
  { id: "add", label: "Add files", Icon: UploadIcon },
  { id: "folders", label: "Folders", Icon: FolderIcon },
  { id: "search", label: "Search", Icon: SearchIcon },
  { id: "activity", label: "Activity", Icon: ActivityIcon },
  { id: "settings", label: "Settings", Icon: SettingsIcon },
];

const STATE_TEXT: Record<Status["state"], string> = {
  idle: "Watching for changes",
  processing: "Reading files",
  clustering: "Grouping by meaning",
  organizing: "Moving files",
};

const pageMotion = {
  initial: { opacity: 0, y: 14, filter: "blur(6px)" },
  animate: { opacity: 1, y: 0, filter: "blur(0px)", transition: { duration: 0.35, ease: [0.22, 1, 0.36, 1] as [number, number, number, number] } },
  exit: { opacity: 0, y: -8, filter: "blur(4px)", transition: { duration: 0.18 } },
};

export default function App() {
  const [page, setPage] = useState<PageId>("map");
  const [selected, setSelected] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const [status, setStatus] = useState<Status | null>(null);
  const [feed, setFeed] = useState<ActivityEvent[]>([]);
  const [toasts, setToasts] = useState<{ id: number; text: string; tone: "info" | "error" }[]>([]);
  const { theme, toggle } = useTheme();
  const uploads = useUploads();
  const themeBtn = useRef<HTMLButtonElement>(null);

  const refreshStatus = useCallback(() => {
    api.status().then(setStatus).catch(() => setStatus(null));
  }, []);
  useEffect(refreshStatus, [refreshStatus, version]);

  const pushToast = (text: string, tone: "info" | "error" = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-2), { id, text, tone }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  };

  const connected = useLive((m) => {
    if (m.type === "graph_changed") setVersion((v) => v + 1);
    if (m.type === "status") setStatus((s) => (s ? { ...s, state: m.state } : s));
    if (m.type === "hello") refreshStatus();
    if (m.type === "activity") {
      setFeed((f) => [m.event, ...f].slice(0, 200));
      uploads.onActivity(m.event);
      if (["user_move", "organized", "folder_created", "undo"].includes(m.event.kind)) pushToast(m.event.message);
      if (m.event.kind === "error") pushToast(m.event.message, "error");
    }
  });

  const bump = () => setVersion((v) => v + 1);
  const go = (p: PageId) => setPage(p);

  const onTheme = () => {
    const r = themeBtn.current?.getBoundingClientRect();
    toggle(r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : undefined);
  };

  const pending = uploads.items.filter((i) => i.stage !== "filed" && i.stage !== "rejected").length;

  return (
    <div className="shell">
      <nav className="rail" aria-label="Main">
        <div className="brand" title="Semantic Entropy File System">
          <motion.svg width="28" height="28" viewBox="0 0 28 28" aria-hidden
            animate={{ rotate: status?.state && status.state !== "idle" ? 360 : 0 }}
            transition={status?.state !== "idle" ? { repeat: Infinity, duration: 3, ease: "linear" } : { duration: 0.6 }}>
            <circle cx="8" cy="9" r="3.2" fill="var(--h1)" />
            <circle cx="19" cy="8" r="2.6" fill="var(--h2)" />
            <circle cx="16" cy="19" r="3.6" fill="var(--h3)" />
            <circle cx="7" cy="19" r="1.8" fill="var(--slate)" />
          </motion.svg>
          <span>SEFS</span>
        </div>
        <ul>
          {NAV.map(({ id, label, Icon }) => (
            <li key={id}>
              <button className={page === id ? "nav active" : "nav"} aria-current={page === id ? "page" : undefined}
                onClick={() => go(id)}>
                {page === id && <motion.span layoutId="nav-pill" className="nav-pill"
                  transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
                <Icon />
                <span className="nav-label">{label}</span>
                {id === "add" && pending > 0 && <span className="badge">{pending}</span>}
              </button>
            </li>
          ))}
        </ul>
        <div className="rail-foot">
          <button ref={themeBtn} className="theme-btn" onClick={onTheme}
            aria-label={theme === "night" ? "Switch to day theme" : "Switch to night theme"}>
            <AnimatePresence mode="wait" initial={false}>
              <motion.span key={theme} initial={{ rotate: -90, scale: 0.4, opacity: 0 }}
                animate={{ rotate: 0, scale: 1, opacity: 1 }} exit={{ rotate: 90, scale: 0.4, opacity: 0 }}
                transition={{ duration: 0.25 }} style={{ display: "inline-flex" }}>
                {theme === "night" ? <SunIcon /> : <MoonIcon />}
              </motion.span>
            </AnimatePresence>
            <span className="nav-label">{theme === "night" ? "Day theme" : "Night theme"}</span>
          </button>
          <div className="engine-state">
            <span className={`dot ${connected ? (status?.state === "idle" ? "ok" : "busy") : "off"}`} />
            <span className="nav-label">{connected ? STATE_TEXT[status?.state ?? "idle"] : "Engine not running"}</span>
          </div>
        </div>
      </nav>

      <main className="main">
        <AnimatePresence mode="wait">
          <motion.div key={!connected && !status ? "offline" : page} className="page-host" {...pageMotion}>
            {!connected && !status ? (
              <Offline />
            ) : page === "map" ? (
              <MapPage version={version} selected={selected} onSelect={setSelected} status={status} onAdd={() => go("add")} />
            ) : page === "overview" ? (
              <Overview version={version} status={status} feed={feed} onSelect={setSelected} onChanged={bump} />
            ) : page === "add" ? (
              <AddFiles status={status} onSelect={setSelected} onShowMap={() => go("map")} />
            ) : page === "folders" ? (
              <FoldersPage version={version} onSelect={setSelected} onChanged={bump} />
            ) : page === "search" ? (
              <SearchPage onSelect={setSelected} />
            ) : page === "activity" ? (
              <ActivityPage version={version} live={feed} onSelect={setSelected} />
            ) : (
              <SettingsPage status={status} onChanged={bump} />
            )}
          </motion.div>
        </AnimatePresence>
      </main>

      <AnimatePresence>
        {selected !== null && (
          <Inspector key="inspector" fileId={selected} version={version} onClose={() => setSelected(null)}
            onSelect={setSelected} onChanged={bump} />
        )}
      </AnimatePresence>

      <DropOverlay onDropped={() => go("add")} />

      <div className="toasts" role="status" aria-live="polite">
        <AnimatePresence>
          {toasts.map((t) => (
            <motion.p key={t.id} className={`toast ${t.tone}`} layout
              initial={{ opacity: 0, y: 24, scale: 0.95 }} animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, x: 40, transition: { duration: 0.2 } }}
              transition={{ type: "spring", stiffness: 420, damping: 30 }}>
              {t.text}
            </motion.p>
          ))}
        </AnimatePresence>
      </div>
    </div>
  );
}

function Offline() {
  return (
    <section className="page narrow">
      <h1>Can't reach the SEFS engine</h1>
      <p className="lede">Start it in PowerShell from the SEFS folder, then this page connects by itself:</p>
      <pre className="code">.\.venv\Scripts\Activate.ps1{"\n"}python -m sefs serve</pre>
    </section>
  );
}
