import { AnimatePresence, motion } from "framer-motion";
import { useMemo, useState } from "react";
import { api, useResource, type ActivityEvent } from "../api";

type Props = { version: number; live: ActivityEvent[]; onSelect: (id: number) => void };
type Filter = "all" | "user" | "system" | "error";

const LABEL: Record<string, string> = {
  file_added: "Added", file_modified: "Changed", file_deleted: "Deleted", file_renamed: "Renamed",
  user_move: "You moved", system_move: "Moved", folder_created: "New folder", folder_renamed: "Folder renamed",
  folder_removed: "Folder removed", folder_moved: "Folder moved", reclustered: "Regrouped",
  organized: "Organized", undo: "Undone", pin: "Pinned", unpin: "Unpinned", error: "Problem",
  recovery: "Recovered", scan: "Scanned",
};

export default function ActivityPage({ version, live, onSelect }: Props) {
  const stored = useResource(() => api.events(300), [version]);
  const [filter, setFilter] = useState<Filter>("all");

  const events = useMemo(() => {
    const byId = new Map<number, ActivityEvent>();
    [...live, ...(stored.data ?? [])].forEach((e) => byId.set(e.id, e));
    return [...byId.values()].sort((a, b) => b.id - a.id).filter((e) =>
      filter === "all" ? true : filter === "error" ? e.kind === "error" : e.source === filter);
  }, [live, stored.data, filter]);

  return (
    <section className="page narrow">
      <h1>Activity</h1>
      <div className="segmented" role="radiogroup" aria-label="Show">
        {(["all", "user", "system", "error"] as Filter[]).map((f) => (
          <button key={f} role="radio" aria-checked={filter === f} className={filter === f ? "on" : ""}
            onClick={() => setFilter(f)}>
            {filter === f && <motion.span layoutId="seg-pill" className="seg-pill" transition={{ type: "spring", stiffness: 500, damping: 36 }} />}
            <span className="seg-label">{f === "all" ? "Everything" : f === "user" ? "Your changes" : f === "system" ? "SEFS changes" : "Problems"}</span>
          </button>
        ))}
      </div>
      <ul className="feed timeline">
        <AnimatePresence initial={false}>
        {events.slice(0, 300).map((e) => (
          <motion.li key={e.id} className={`${e.source} ${e.kind}`} layout
            initial={{ opacity: 0, x: -16, backgroundColor: "var(--flash)" }}
            animate={{ opacity: 1, x: 0, backgroundColor: "rgba(0,0,0,0)" }} transition={{ duration: 0.5 }}>
            <span className="kind">{LABEL[e.kind] ?? e.kind}</span>
            <span className="msg">
              {e.file_id ? <button className="link" onClick={() => onSelect(e.file_id!)}>{e.message}</button> : e.message}
              {e.old_path && e.path && (e.kind === "user_move" || e.kind === "folder_moved") && (
                <span className="muted small path-line">{e.old_path} to {e.path}</span>
              )}
            </span>
            <time dateTime={e.created_at}>{new Date(e.created_at).toLocaleTimeString()}</time>
          </motion.li>
        ))}
        </AnimatePresence>
        {events.length === 0 && <li className="muted">Nothing to show.</li>}
      </ul>
    </section>
  );
}
