import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useState } from "react";
import { api, useResource } from "../api";
import TiltCard from "../components/TiltCard";
import { useTheme } from "../theme";
import { folderColors, pct } from "../util";

type Props = { version: number; onSelect: (id: number) => void; onChanged: () => void };

function Ring({ value, color }: { value: number; color: string }) {
  const r = 16, c = 2 * Math.PI * r;
  return (
    <svg width="44" height="44" viewBox="0 0 44 44" aria-label={`cohesion ${pct(value)}`} role="img">
      <circle cx="22" cy="22" r={r} className="ring-track" />
      <motion.circle cx="22" cy="22" r={r} fill="none" stroke={color} strokeWidth="4" strokeLinecap="round"
        transform="rotate(-90 22 22)" strokeDasharray={c}
        initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - Math.max(0, Math.min(1, value))) }}
        transition={{ duration: 1, ease: "easeOut" }} />
    </svg>
  );
}

export default function FoldersPage({ version, onSelect, onChanged }: Props) {
  const folders = useResource(api.folders, [version]);
  const { theme } = useTheme();
  const [current, setCurrent] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const files = useResource(() => (current === null ? Promise.resolve([]) : api.files(current)), [current, version]);

  useEffect(() => {
    if (current === null && folders.data?.length) setCurrent(folders.data[0].id);
  }, [folders.data, current]);

  const colors = folderColors(folders.data ?? [], theme);
  const folder = folders.data?.find((f) => f.id === current);

  const rename = async () => {
    if (!folder || !name.trim()) return;
    try {
      await api.renameFolder(folder.id, name.trim());
      setEditing(false);
      setErr(null);
      onChanged();
      folders.reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <section className="page">
      <h1>Folders</h1>
      {folders.data?.length === 0 && <p className="muted">No folders yet. They appear as soon as related documents arrive.</p>}
      <motion.div className="folder-grid" initial="hide" animate="show"
        variants={{ show: { transition: { staggerChildren: 0.05 } } }}>
        {folders.data?.map((fo) => {
          const c = colors.get(fo.id)!;
          return (
            <TiltCard key={fo.id} max={10} className={fo.id === current ? "folder-card on" : "folder-card"}
              style={{ ["--fc" as string]: c }}
              variants={{ hide: { opacity: 0, y: 30, rotateY: -20 }, show: { opacity: 1, y: 0, rotateY: 0 } }}
              onClick={() => { setCurrent(fo.id); setEditing(false); }} role="button" tabIndex={0}
              onKeyDown={(e) => e.key === "Enter" && setCurrent(fo.id)} aria-pressed={fo.id === current}>
              <div className="fc-top">
                <Ring value={fo.cohesion} color={c} />
                <span className="fc-count">{fo.file_count}</span>
              </div>
              <h3 style={{ color: c }}>{fo.name}</h3>
              <p className="muted small">{fo.is_fallback ? "Not close to any group yet" : fo.keywords.slice(0, 4).join(", ")}</p>
            </TiltCard>
          );
        })}
      </motion.div>

      <AnimatePresence mode="wait">
        {folder && (
          <motion.div key={folder.id} className="folder-detail" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.25 }}>
            <header>
              {editing ? (
                <form className="rename" onSubmit={(e) => { e.preventDefault(); rename(); }}>
                  <input autoFocus value={name} onChange={(e) => setName(e.target.value)} aria-label="Folder name" maxLength={120} />
                  <button className="btn primary" type="submit">Rename folder</button>
                  <button className="btn ghost" type="button" onClick={() => setEditing(false)}>Cancel</button>
                </form>
              ) : (
                <div className="title-row">
                  <h2 style={{ color: colors.get(folder.id) }}>{folder.name}</h2>
                  <button className="btn ghost" onClick={() => { setName(folder.name); setEditing(true); }}>Rename</button>
                </div>
              )}
              {err && <p className="error-text">{err}</p>}
              <p className="path">{folder.path}</p>
              <p className="muted">
                {folder.is_fallback
                  ? "Documents that aren't close enough to any group yet. They move as soon as related documents appear."
                  : folder.name_locked
                    ? "You named this folder, so SEFS keeps the name."
                    : `Named after its most distinctive terms: ${folder.keywords.slice(0, 5).join(", ")}.`}
                {folder.pending_name && ` Will be renamed to "${folder.pending_name}" on the next organize.`}
              </p>
            </header>
            <table className="files">
              <thead>
                <tr><th scope="col">Document</th><th scope="col">Fit</th><th scope="col">State</th></tr>
              </thead>
              <motion.tbody initial="hide" animate="show" variants={{ show: { transition: { staggerChildren: 0.03 } } }}>
                {files.data?.map((f) => (
                  <motion.tr key={f.id} variants={{ hide: { opacity: 0, x: -10 }, show: { opacity: 1, x: 0 } }}
                    onClick={() => onSelect(f.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onSelect(f.id)}>
                    <td><span className="fname">{f.name}</span><span className="muted small">{f.keywords.slice(0, 3).join(", ")}</span></td>
                    <td className="num">{f.status === "ready" ? pct(f.similarity) : "–"}</td>
                    <td>{f.pinned ? "Pinned by you" : f.misplaced ? `Moving to ${f.target_folder}` : f.status === "ready" ? "In place" : f.status}</td>
                  </motion.tr>
                ))}
              </motion.tbody>
            </table>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
