// Thin typed client for the SEFS backend (REST + one WebSocket).

import { useEffect, useRef, useState } from "react";

declare global {
  interface Window {
    sefs?: {
      apiBase: string;
      token: string;
      pickFolder: () => Promise<string | null>;
      rememberRoot: (root: string) => Promise<void>;
    };
  }
}

// Served by the engine itself -> same origin. Vite dev server (5173) -> engine on 8765.
const sameOrigin = window.location.protocol.startsWith("http") && window.location.port !== "5173";
const API_BASE: string =
  window.sefs?.apiBase ??
  (import.meta.env.VITE_SEFS_API as string | undefined) ??
  (sameOrigin ? window.location.origin : "http://127.0.0.1:8765");
const TOKEN: string = window.sefs?.token ?? (import.meta.env.VITE_SEFS_TOKEN as string | undefined) ?? "";

export type FileNode = {
  id: number;
  name: string;
  path: string;
  ext: string;
  size: number;
  status: "pending" | "ready" | "empty" | "error" | "missing";
  error: string | null;
  summary: string;
  word_count: number;
  page_count: number;
  keywords: string[];
  folder_id: number | null;
  folder: string | null;
  target_folder_id: number | null;
  target_folder: string | null;
  misplaced: boolean;
  similarity: number;
  entropy: number;
  pinned: boolean;
  x: number;
  y: number;
  z: number;
  processed_at: string | null;
};

export type FileDetail = FileNode & {
  similar: { id: number; name: string; similarity: number; folder: string | null }[];
};

export type FolderInfo = {
  id: number;
  name: string;
  path: string;
  keywords: string[];
  reason: string;
  pending_name: string | null;
  name_locked: boolean;
  is_fallback: boolean;
  cohesion: number;
  active: boolean;
  file_count: number;
  x?: number;
  y?: number;
  z?: number;
};

export type Graph = {
  files: FileNode[];
  folders: FolderInfo[];
  edges: { source: number; target: number; similarity: number }[];
};

export type Metrics = {
  entropy: number;
  disorder: number;
  uncertainty: number;
  misplaced: number;
  files: number;
  folders: number;
};

export type Status = {
  state: "idle" | "processing" | "clustering" | "organizing";
  root: string;
  embedder: string;
  watching: boolean;
  queue: number;
  pending: number;
  auto_organize: boolean;
  dry_run: boolean;
  threshold: number | null;
  last_recluster: string | null;
  last_error: string | null;
  metrics: Metrics;
};

export type ActivityEvent = {
  id: number;
  kind: string;
  source: "user" | "system";
  message: string;
  path: string | null;
  old_path: string | null;
  file_id: number | null;
  created_at: string;
};

export type Explanation = {
  summary: string;
  folder: string | null;
  similarity: number;
  entropy: number;
  confidence: "high" | "medium" | "low";
  shared_concepts: string[];
  file_keywords: string[];
  folder_keywords: string[];
  runner_up: string | null;
  runner_up_similarity: number;
  pinned: boolean;
};

export type SearchResult = FileNode & {
  score: number;
  snippet: string;
  page: number | null;
  matched_terms: string[];
};

export type Plan = {
  moves: { file_id: number; name: string; from: string; to: string | null; similarity: number }[];
  renames: { folder_id: number; from: string; to: string }[];
};

export type SettingsData = {
  root: string;
  embedder: string;
  model_name: string;
  similarity_threshold: number | null;
  min_cluster_size: number;
  hysteresis_margin: number;
  fallback_folder: string;
  auto_organize: boolean;
  dry_run: boolean;
  excluded_dirs: string[];
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(API_BASE + path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(TOKEN ? { "X-SEFS-Token": TOKEN } : {}),
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const api = {
  status: () => request<Status>("/api/status"),
  graph: () => request<Graph>("/api/graph"),
  folders: () => request<FolderInfo[]>("/api/folders"),
  files: (folderId?: number) =>
    request<FileNode[]>(folderId === undefined ? "/api/files" : `/api/files?folder_id=${folderId}`),
  file: (id: number) => request<FileDetail>(`/api/files/${id}`),
  fileText: (id: number) => request<{ text: string; truncated: boolean }>(`/api/files/${id}/text`),
  explain: (id: number) => request<Explanation>(`/api/files/${id}/explain`),
  open: (id: number, reveal = false) => request(`/api/files/${id}/open?reveal=${reveal}`, json("POST")),
  pin: (id: number, pinned: boolean) => request(`/api/files/${id}/pin`, json("POST", { pinned })),
  move: (id: number, folderId: number) => request(`/api/files/${id}/move`, json("POST", { folder_id: folderId })),
  renameFolder: (id: number, name: string) => request(`/api/folders/${id}`, json("PATCH", { name })),
  search: (q: string) => request<{ results: SearchResult[] }>(`/api/search?q=${encodeURIComponent(q)}&limit=15`),
  events: (limit = 100) => request<ActivityEvent[]>(`/api/events?limit=${limit}`),
  history: () => request<{ entropy: number; disorder: number; at: string }[]>("/api/metrics/history"),
  plan: () => request<Plan>("/api/plan"),
  organize: () => request<{ moved: number; renamed: number; failed: number }>("/api/organize", json("POST")),
  undo: () => request<{ undone: number }>("/api/undo", json("POST", {})),
  scan: () => request("/api/scan", json("POST")),
  settings: () => request<SettingsData>("/api/settings"),
  saveSettings: (s: Partial<SettingsData> & { auto_threshold?: boolean }) =>
    request<SettingsData>("/api/settings", json("PUT", s)),
  setWorkspace: async (root: string) => {
    const st = await request<Status>("/api/workspace", json("PUT", { root }));
    await window.sefs?.rememberRoot(root);
    return st;
  },
};

export type LiveMessage =
  | { type: "hello"; status: Omit<Status, "metrics"> }
  | { type: "status"; state: Status["state"] }
  | { type: "activity"; event: ActivityEvent }
  | { type: "graph_changed" };

/** Subscribe to backend pushes; reconnects with backoff. Returns connection state. */
export function useLive(onMessage: (m: LiveMessage) => void): boolean {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onMessage);
  handler.current = onMessage;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry = 500;
    let timer: number | undefined;
    let closed = false;
    const connect = () => {
      const url = API_BASE.replace(/^http/, "ws") + "/ws" + (TOKEN ? `?token=${TOKEN}` : "");
      ws = new WebSocket(url);
      ws.onopen = () => {
        retry = 500;
        setConnected(true);
      };
      ws.onmessage = (e) => {
        try {
          handler.current(JSON.parse(e.data));
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) {
          timer = window.setTimeout(connect, retry);
          retry = Math.min(retry * 2, 8000);
        }
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      ws?.close();
    };
  }, []);
  return connected;
}

/** Load something and reload it whenever `deps` change or `reload()` is called. */
export function useResource<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    load()
      .then((d) => {
        if (live) {
          setData(d);
          setError(null);
        }
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, reload: () => setTick((t) => t + 1) };
}

export type UploadResult = { name: string; path?: string; size?: number; status: "saved" | "rejected"; error?: string };

/** Upload with progress (fetch has no upload progress, XHR does). */
export function uploadFiles(files: File[], onProgress: (fraction: number) => void): Promise<UploadResult[]> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", API_BASE + "/api/upload");
    if (TOKEN) xhr.setRequestHeader("X-SEFS-Token", TOKEN);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText).files);
      else reject(new ApiError(xhr.status, xhr.responseText || xhr.statusText));
    };
    xhr.onerror = () => reject(new ApiError(0, "Could not reach the SEFS engine"));
    xhr.send(form);
  });
}

export const canPickFolder = () => Boolean(window.sefs?.pickFolder);
export const pickFolder = () => window.sefs?.pickFolder() ?? Promise.resolve(null);
