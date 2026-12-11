import { AnimatePresence, motion } from "framer-motion";
import { useMemo, useState } from "react";
import { api, useResource, type Status } from "../api";
import { UploadIcon } from "../components/Icons";
import Map3D from "../three/Map3D";
import { useTheme } from "../theme";
import { entropyWords, fallbackHue, folderColors } from "../util";

type Props = {
  version: number;
  selected: number | null;
  onSelect: (id: number | null) => void;
  status: Status | null;
  onAdd: () => void;
};

export default function MapPage({ version, selected, onSelect, status, onAdd }: Props) {
  const { data, error } = useResource(api.graph, [version]);
  const { theme } = useTheme();
  const [focusFolder, setFocusFolder] = useState<number | null>(null);
  const [autoRotate, setAutoRotate] = useState(true);
  const [resetKey, setResetKey] = useState(0);
  const [hover, setHover] = useState<string | null>(null);

  const colors = useMemo(() => folderColors(data?.folders ?? [], theme), [data, theme]);
  const ready = data?.files.filter((f) => f.status === "ready") ?? [];
  const regions = useMemo(() => {
    if (!data) return [];
    return data.folders
      .map((fo) => ({ fo, count: ready.filter((f) => (f.target_folder_id ?? f.folder_id) === fo.id).length }))
      .filter((r) => r.count > 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);
  const m = status?.metrics;

  if (error) return <section className="page"><p className="error-text">Couldn't load the map: {error}</p></section>;

  return (
    <section className="map-page">
      <header className="map-head">
        <div>
          <h1>{ready.length === 0 ? "Your workspace is empty" : `${ready.length} documents in ${regions.length} folders`}</h1>
          {m && m.files > 0 && (
            <p className="muted">
              Workspace is {entropyWords(m.entropy)}, entropy {m.entropy.toFixed(2)}
              {m.misplaced > 0 ? `. ${m.misplaced} waiting to be moved.` : "."}
            </p>
          )}
        </div>
        {ready.length > 0 && (
          <div className="map-tools">
            <button className={autoRotate ? "chip on" : "chip"} aria-pressed={autoRotate} onClick={() => setAutoRotate(!autoRotate)}>
              Auto-rotate
            </button>
            <button className="chip" onClick={() => { setResetKey((k) => k + 1); onSelect(null); setFocusFolder(null); }}>
              Reset view
            </button>
          </div>
        )}
      </header>

      {data && ready.length === 0 ? (
        <motion.div className="empty-hero" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }}>
          <motion.div className="empty-orbit" animate={{ rotate: 360 }} transition={{ repeat: Infinity, duration: 18, ease: "linear" }}>
            {[0, 1, 2, 3, 4].map((i) => <span key={i} style={{ transform: `rotate(${i * 72}deg) translateX(110px)`, background: `var(--h${(i % 5) + 1})` }} />)}
          </motion.div>
          <h2>Drop documents here or add them from your computer</h2>
          <p className="muted">SEFS reads each PDF or text file, groups files that talk about the same thing, and names a folder after what they share.</p>
          <button className="btn primary big" onClick={onAdd}><UploadIcon /> Add files</button>
          <p className="muted small">Workspace folder: {status?.root}</p>
        </motion.div>
      ) : (
        <div className="map-stage">
          {data && (
            <Map3D graph={data} colors={colors} fallback={fallbackHue(theme)} theme={theme} selected={selected}
              focusFolder={focusFolder} autoRotate={autoRotate} resetKey={resetKey} onSelect={onSelect} onHover={setHover} />
          )}
          <AnimatePresence>
            {hover && (
              <motion.div className="map-hover" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
                {hover}
              </motion.div>
            )}
          </AnimatePresence>
          <motion.ul className="legend3d" aria-label="Folders" initial="hide" animate="show"
            variants={{ show: { transition: { staggerChildren: 0.05 } } }}>
            {regions.map(({ fo, count }) => (
              <motion.li key={fo.id} variants={{ hide: { opacity: 0, x: 20 }, show: { opacity: 1, x: 0 } }}>
                <button className={focusFolder === fo.id ? "on" : ""} aria-pressed={focusFolder === fo.id}
                  onClick={() => setFocusFolder(focusFolder === fo.id ? null : fo.id)}>
                  <i style={{ background: colors.get(fo.id), boxShadow: `0 0 12px ${colors.get(fo.id)}` }} />
                  <span>{fo.name}</span>
                  <em>{count}</em>
                </button>
              </motion.li>
            ))}
            <li className="legend-note">Drag to rotate, scroll to zoom, click a sphere to inspect it. Wireframe spheres are about to move; a ring means you pinned it.</li>
          </motion.ul>
        </div>
      )}
    </section>
  );
}
