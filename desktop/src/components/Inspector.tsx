import { motion } from "framer-motion";
import { useState } from "react";
import { api, useResource } from "../api";
import { bytes, pct } from "../util";
import { CloseIcon, PinIcon } from "./Icons";

type Props = {
  fileId: number;
  version: number;
  onClose: () => void;
  onSelect: (id: number) => void;
  onChanged: () => void;
};

export default function Inspector({ fileId, version, onClose, onSelect, onChanged }: Props) {
  const file = useResource(() => api.file(fileId), [fileId, version]);
  const why = useResource(() => api.explain(fileId), [fileId, version]);
  const folders = useResource(api.folders, [version]);
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      onChanged();
      file.reload();
      why.reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const f = file.data;
  const w = why.data;

  return (
    <motion.aside className="inspector" aria-label="Document details"
      initial={{ x: 380, opacity: 0, rotateY: -12 }} animate={{ x: 0, opacity: 1, rotateY: 0 }}
      exit={{ x: 380, opacity: 0, rotateY: -12 }} transition={{ type: "spring", stiffness: 260, damping: 30 }}>
      <div className="insp-head">
        <h2 title={f?.path}>{f?.name ?? "Loading…"}</h2>
        <button className="icon-btn" onClick={onClose} aria-label="Close details"><CloseIcon /></button>
      </div>
      {file.error && <p className="error-text">{file.error}</p>}
      {f && (
        <div className="insp-body">
          <p className="path">{f.path}</p>
          <p className="facts">
            {f.ext.replace(".", "").toUpperCase()} file, {bytes(f.size)}
            {f.page_count > 1 ? `, ${f.page_count} pages` : ""}, {f.word_count.toLocaleString()} words
          </p>

          {f.status !== "ready" ? (
            <p className="note">
              {f.status === "error" ? `Couldn't read this file: ${f.error}` :
                f.status === "empty" ? "No text found. Scanned PDFs need OCR before SEFS can sort them." :
                  "Waiting to be read."}
            </p>
          ) : (
            <>
              {w && (
                <section className="why">
                  <h3>Why it's here</h3>
                  <p>{w.summary}</p>
                  {!w.pinned && w.folder && (
                    <div className="fitbar" aria-label={`Fit ${pct(w.similarity)}, confidence ${w.confidence}`}>
                      <div className="fitbar-track"><motion.div className="fitbar-fill" initial={{ width: 0 }} animate={{ width: pct(Math.max(0, w.similarity)) }} transition={{ duration: 0.8, ease: "easeOut" }} /></div>
                      <span>{w.confidence} confidence</span>
                    </div>
                  )}
                </section>
              )}
              {f.summary && <p className="summary">{f.summary}</p>}
              {f.keywords.length > 0 && (
                <p className="keywords"><span className="muted">About </span>{f.keywords.slice(0, 6).join(", ")}</p>
              )}
            </>
          )}

          <div className="actions">
            <button className="btn primary" disabled={busy} onClick={() => act(() => api.open(f.id))}>Open</button>
            <button className="btn" disabled={busy} onClick={() => act(() => api.open(f.id, true))}>Show in folder</button>
            <button className="btn" disabled={busy} aria-pressed={f.pinned}
              onClick={() => act(() => api.pin(f.id, !f.pinned))}>
              <PinIcon width={16} height={16} /> {f.pinned ? "Unpin" : "Pin here"}
            </button>
          </div>

          {folders.data && (
            <label className="field">
              <span>Move to folder</span>
              <select value="" disabled={busy}
                onChange={(e) => e.target.value && act(() => api.move(f.id, Number(e.target.value)))}>
                <option value="">Choose a folder…</option>
                {folders.data.filter((fo) => fo.id !== f.folder_id).map((fo) => (
                  <option key={fo.id} value={fo.id}>{fo.name}</option>
                ))}
              </select>
            </label>
          )}
          {err && <p className="error-text">{err}</p>}

          {f.similar.length > 0 && (
            <section>
              <h3>Closest documents</h3>
              <ul className="similar">
                {f.similar.map((s) => (
                  <li key={s.id}>
                    <button onClick={() => onSelect(s.id)}>
                      <span>{s.name}</span>
                      <em>{pct(s.similarity)}</em>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {f.status === "ready" && (
            <section>
              {text === null ? (
                <button className="btn ghost" onClick={() => api.fileText(f.id).then((t) => setText(t.text))}>
                  Read extracted text
                </button>
              ) : (
                <>
                  <h3>Extracted text</h3>
                  <pre className="extract">{text}</pre>
                </>
              )}
            </section>
          )}
        </div>
      )}
    </motion.aside>
  );
}
