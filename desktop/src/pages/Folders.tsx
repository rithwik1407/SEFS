import { useEffect, useState } from "react";
import { api, useResource } from "../api";
import { folderColors, pct } from "../util";

type Props = { version: number; onSelect: (id: number) => void; onChanged: () => void };

export default function FoldersPage({ version, onSelect, onChanged }: Props) {
  const folders = useResource(api.folders, [version]);
  const [current, setCurrent] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const files = useResource(() => (current === null ? Promise.resolve([]) : api.files(current)), [current, version]);

  useEffect(() => {
    if (current === null && folders.data?.length) setCurrent(folders.data[0].id);
  }, [folders.data, current]);

  const colors = folderColors(folders.data ?? []);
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
    <section className="page split">
      <nav className="folder-list" aria-label="Semantic folders">
        <h1>Folders</h1>
        {folders.data?.length === 0 && <p className="muted">No folders yet. They are created as soon as related documents arrive.</p>}
        <ul>
          {folders.data?.map((fo) => (
            <li key={fo.id}>
              <button className={fo.id === current ? "on" : ""} onClick={() => { setCurrent(fo.id); setEditing(false); }}>
                <i style={{ background: colors.get(fo.id) }} />
                <span>{fo.name}</span>
                <em>{fo.file_count}</em>
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <div className="folder-detail">
        {folder && (
          <>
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
                  ? "Documents that aren't close enough to any group yet."
                  : folder.name_locked
                    ? "You named this folder, so SEFS keeps the name."
                    : `Named after ${folder.reason.replace("most distinctive terms in this group: ", "its most distinctive terms: ").split(" (")[0]}.`}
                {folder.pending_name && ` Will be renamed to “${folder.pending_name}” on the next organize.`}
              </p>
            </header>
            <table className="files">
              <thead>
                <tr><th scope="col">Document</th><th scope="col">Fit</th><th scope="col">State</th></tr>
              </thead>
              <tbody>
                {files.data?.map((f) => (
                  <tr key={f.id} onClick={() => onSelect(f.id)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && onSelect(f.id)}>
                    <td><span className="fname">{f.name}</span><span className="muted small">{f.keywords.slice(0, 3).join(", ")}</span></td>
                    <td className="num">{f.status === "ready" ? pct(f.similarity) : "–"}</td>
                    <td>{f.pinned ? "Pinned by you" : f.misplaced ? `Moving to ${f.target_folder}` : f.status === "ready" ? "In place" : f.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </section>
  );
}
