// Tracks files the user adds, from upload to "filed into <folder>", using the
// engine's live activity events. Shared by the Add files page and the
// drop-anywhere overlay.

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { uploadFiles, type ActivityEvent } from "./api";

export type UploadStage = "uploading" | "saved" | "read" | "filed" | "rejected";

export type UploadItem = {
  key: string;
  name: string;
  size: number;
  stage: UploadStage;
  progress: number;
  folder?: string;
  error?: string;
  fileId?: number;
};

type Ctx = {
  items: UploadItem[];
  add: (files: File[]) => void;
  onActivity: (e: ActivityEvent) => void;
  clearDone: () => void;
};

const UploadContext = createContext<Ctx>({ items: [], add: () => {}, onActivity: () => {}, clearDone: () => {} });

const ACCEPT = [".pdf", ".txt", ".md"];
export const acceptAttr = ACCEPT.join(",");
const accepted = (f: File) => ACCEPT.some((ext) => f.name.toLowerCase().endsWith(ext));
const base = (p: string | null) => (p ? p.split("/").pop() ?? p : "");

export function UploadProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<UploadItem[]>([]);
  const seq = useRef(0);

  const patch = (key: string, p: Partial<UploadItem>) =>
    setItems((list) => list.map((it) => (it.key === key ? { ...it, ...p } : it)));

  const add = useCallback((files: File[]) => {
    if (!files.length) return;
    const batch = files.map((f) => ({
      key: `u${++seq.current}`,
      name: f.name,
      size: f.size,
      stage: accepted(f) ? ("uploading" as const) : ("rejected" as const),
      progress: 0,
      error: accepted(f) ? undefined : "Only PDF, TXT and MD files can be organized",
    }));
    setItems((list) => [...batch, ...list]);
    const sendable = files.filter(accepted);
    const keys = batch.filter((b) => b.stage === "uploading").map((b) => b.key);
    if (!sendable.length) return;
    uploadFiles(sendable, (fr) => keys.forEach((k) => patch(k, { progress: fr })))
      .then((results) => {
        results.forEach((r, i) => {
          const k = keys[i];
          if (!k) return;
          if (r.status === "saved") patch(k, { stage: "saved", progress: 1, name: r.name });
          else patch(k, { stage: "rejected", error: r.error });
        });
      })
      .catch((err: Error) => keys.forEach((k) => patch(k, { stage: "rejected", error: err.message })));
  }, []);

  const onActivity = useCallback((e: ActivityEvent) => {
    setItems((list) => {
      let changed = false;
      const next = list.map((it) => {
        if (it.stage === "rejected" || it.stage === "filed") return it;
        if ((e.kind === "file_added" || e.kind === "file_modified") && base(e.path) === it.name && it.stage !== "read") {
          changed = true;
          return { ...it, stage: "read" as const, fileId: e.file_id ?? undefined };
        }
        if (e.kind === "system_move" && base(e.old_path) === it.name) {
          changed = true;
          const folder = e.path?.includes("/") ? e.path.split("/")[0] : undefined;
          return { ...it, stage: "filed" as const, folder, fileId: e.file_id ?? it.fileId, name: base(e.path) || it.name };
        }
        if (e.kind === "error" && e.path && base(e.path) === it.name) {
          changed = true;
          return { ...it, stage: "rejected" as const, error: e.message };
        }
        return it;
      });
      return changed ? next : list;
    });
  }, []);

  const clearDone = useCallback(() => setItems((l) => l.filter((it) => it.stage !== "filed" && it.stage !== "rejected")), []);

  return <UploadContext.Provider value={{ items, add, onActivity, clearDone }}>{children}</UploadContext.Provider>;
}

export const useUploads = () => useContext(UploadContext);
