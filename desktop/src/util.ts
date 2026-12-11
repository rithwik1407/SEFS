import type { FolderInfo } from "./api";

// Muted, distinguishable hues that read on the fog background (checked for
// >= 3:1 contrast against #EEF1F4 as dots and region outlines).
const HUES = ["#3D6FD8", "#C9772F", "#23927A", "#AE4C86", "#6F8A1F", "#7E62C9", "#BF4B44", "#2F8FB8",
  "#9A7B2E", "#5C6FA8"];
export const FALLBACK_HUE = "#8C98A6";

export function folderColors(folders: Pick<FolderInfo, "id" | "is_fallback">[]): Map<number, string> {
  const m = new Map<number, string>();
  const ordered = [...folders].sort((a, b) => a.id - b.id);
  let i = 0;
  for (const f of ordered) m.set(f.id, f.is_fallback ? FALLBACK_HUE : HUES[i++ % HUES.length]);
  return m;
}

export const pct = (v: number, digits = 0) => `${(v * 100).toFixed(digits)}%`;

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 ** 2).toFixed(1)} MB`;
}

export function ago(iso: string | null): string {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 10) return "just now";
  if (s < 60) return `${Math.round(s)} s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export function entropyWords(e: number): string {
  if (e < 0.1) return "in order";
  if (e < 0.3) return "mostly in order";
  if (e < 0.6) return "getting messy";
  return "disordered";
}
