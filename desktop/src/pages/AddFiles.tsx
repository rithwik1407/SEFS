import { AnimatePresence, motion } from "framer-motion";
import { useRef, useState } from "react";
import type { Status } from "../api";
import { FileIcon, UploadIcon } from "../components/Icons";
import { acceptAttr, useUploads, type UploadStage } from "../uploads";
import { bytes } from "../util";

type Props = { status: Status | null; onSelect: (id: number) => void; onShowMap: () => void };

const STEPS: { stage: UploadStage; label: string }[] = [
  { stage: "uploading", label: "Uploading" },
  { stage: "saved", label: "Saved" },
  { stage: "read", label: "Read" },
  { stage: "filed", label: "Filed" },
];
const order = (s: UploadStage) => STEPS.findIndex((x) => x.stage === s);

export default function AddFiles({ status, onSelect, onShowMap }: Props) {
  const { items, add, clearDone } = useUploads();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);

  const waitingForOrganize = status && (!status.auto_organize || status.dry_run);

  return (
    <section className="page narrow">
      <h1>Add files</h1>
      <p className="lede">
        Files are copied into your workspace, read, and moved into a folder named after their content. Nothing leaves this computer.
      </p>

      <motion.label className={over ? "dropzone over" : "dropzone"} whileHover={{ scale: 1.01 }} whileTap={{ scale: 0.99 }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={() => setOver(false)}>
        <input ref={input} type="file" multiple accept={acceptAttr} className="sr-only"
          onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <motion.span className="dz-icon" animate={over ? { y: -6, scale: 1.1 } : { y: 0, scale: 1 }}>
          <UploadIcon width={36} height={36} />
        </motion.span>
        <strong>Choose files or drop them here</strong>
        <span className="muted">PDF, TXT or MD, up to 200 MB each. You can also drop files anywhere in the window.</span>
      </motion.label>

      {waitingForOrganize && (
        <p className="note">Automatic moving is off, so new files are read and grouped but stay where they are until you press "Move files" on the Overview page.</p>
      )}

      {items.length > 0 && (
        <div className="upload-head">
          <h2>This session</h2>
          <div className="row">
            <button className="btn ghost" onClick={onShowMap}>See them on the map</button>
            <button className="btn ghost" onClick={clearDone}>Clear finished</button>
          </div>
        </div>
      )}
      <ul className="uploads">
        <AnimatePresence initial={false}>
          {items.map((it) => {
            const idx = order(it.stage);
            return (
              <motion.li key={it.key} layout initial={{ opacity: 0, y: -12, rotateX: -30 }}
                animate={{ opacity: 1, y: 0, rotateX: 0 }} exit={{ opacity: 0, height: 0, marginBottom: 0 }}
                transition={{ type: "spring", stiffness: 300, damping: 28 }} className={`upload ${it.stage}`}>
                <FileIcon className="up-icon" />
                <div className="up-main">
                  <div className="up-title">
                    {it.fileId ? <button className="link" onClick={() => onSelect(it.fileId!)}>{it.name}</button> : <span>{it.name}</span>}
                    <span className="muted small">{bytes(it.size)}</span>
                  </div>
                  {it.stage === "rejected" ? (
                    <p className="error-text small">{it.error}</p>
                  ) : (
                    <>
                      <ol className="steps" aria-label={`Progress: ${STEPS[idx]?.label}`}>
                        {STEPS.map((s, i) => (
                          <li key={s.stage} className={i < idx ? "done" : i === idx ? "now" : ""}>
                            <motion.i layout animate={i === idx && s.stage !== "filed" ? { scale: [1, 1.35, 1] } : { scale: 1 }}
                              transition={{ repeat: i === idx && s.stage !== "filed" ? Infinity : 0, duration: 1.1 }} />
                            {s.label}
                          </li>
                        ))}
                      </ol>
                      {it.stage === "uploading" && (
                        <div className="bar"><motion.b animate={{ width: `${Math.round(it.progress * 100)}%` }} /></div>
                      )}
                      {it.stage === "filed" && (
                        <motion.p className="filed" initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }}>
                          Filed in <strong>{it.folder ?? "the workspace"}</strong>
                        </motion.p>
                      )}
                    </>
                  )}
                </div>
              </motion.li>
            );
          })}
        </AnimatePresence>
      </ul>
    </section>
  );
}
