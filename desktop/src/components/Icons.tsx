// Small stroke icons, 20px grid, currentColor.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement>;
const base = (p: P) => ({
  width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor",
  strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const,
  "aria-hidden": true, ...p,
});

export const MapIcon = (p: P) => (
  <svg {...base(p)}><circle cx="10" cy="10" r="7" /><ellipse cx="10" cy="10" rx="7" ry="2.8" /><circle cx="7" cy="8" r="1" fill="currentColor" /><circle cx="13" cy="12" r="1" fill="currentColor" /></svg>
);
export const OverviewIcon = (p: P) => (
  <svg {...base(p)}><path d="M3 16h14" /><path d="M5 13V9M9 13V5M13 13v-3M17 13V7" /></svg>
);
export const UploadIcon = (p: P) => (
  <svg {...base(p)}><path d="M10 13V3M6 7l4-4 4 4" /><path d="M3 13v2.5A1.5 1.5 0 0 0 4.5 17h11a1.5 1.5 0 0 0 1.5-1.5V13" /></svg>
);
export const FolderIcon = (p: P) => (
  <svg {...base(p)}><path d="M3 6.5a1.5 1.5 0 0 1 1.5-1.5h3l1.5 2h6.5A1.5 1.5 0 0 1 17 8.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 14.5z" /></svg>
);
export const SearchIcon = (p: P) => (
  <svg {...base(p)}><circle cx="9" cy="9" r="5" /><path d="m13 13 4 4" /></svg>
);
export const ActivityIcon = (p: P) => (
  <svg {...base(p)}><path d="M2 10h3l2-5 4 10 2-5h5" /></svg>
);
export const SettingsIcon = (p: P) => (
  <svg {...base(p)}><circle cx="10" cy="10" r="2.5" /><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" /></svg>
);
export const PinIcon = (p: P) => (
  <svg {...base(p)}><path d="M8 3h4l-.5 5 2.5 2.5H6L8.5 8z" /><path d="M10 10.5V17" /></svg>
);
export const CloseIcon = (p: P) => (
  <svg {...base(p)}><path d="m5 5 10 10M15 5 5 15" /></svg>
);
export const SunIcon = (p: P) => (
  <svg {...base(p)}><circle cx="10" cy="10" r="3.5" /><path d="M10 1.5v2M10 16.5v2M1.5 10h2M16.5 10h2M4 4l1.4 1.4M14.6 14.6 16 16M4 16l1.4-1.4M14.6 5.4 16 4" /></svg>
);
export const MoonIcon = (p: P) => (
  <svg {...base(p)}><path d="M16 12.5A7 7 0 0 1 7.5 4a7 7 0 1 0 8.5 8.5z" /></svg>
);
export const FileIcon = (p: P) => (
  <svg {...base(p)}><path d="M5 2.5h6.5L15 6v11.5H5z" /><path d="M11.5 2.5V6H15" /></svg>
);
