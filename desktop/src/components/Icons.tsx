// Small stroke icons, 20px grid, currentColor.
import type { SVGProps } from "react";

const base = (p: SVGProps<SVGSVGElement>) => ({
  width: 20, height: 20, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor",
  strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const,
  "aria-hidden": true, ...p,
});

export const MapIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="6" cy="7" r="2" /><circle cx="14" cy="6" r="1.6" /><circle cx="12" cy="14" r="2.2" /><path d="M3 15c3-1 4-4 7-4s5 2 7 1" /></svg>
);
export const OverviewIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M3 16h14" /><path d="M5 13V9M9 13V5M13 13v-3M17 13V7" /></svg>
);
export const FolderIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M3 6.5a1.5 1.5 0 0 1 1.5-1.5h3l1.5 2h6.5A1.5 1.5 0 0 1 17 8.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 14.5z" /></svg>
);
export const SearchIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="9" cy="9" r="5" /><path d="m13 13 4 4" /></svg>
);
export const ActivityIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M2 10h3l2-5 4 10 2-5h5" /></svg>
);
export const SettingsIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><circle cx="10" cy="10" r="2.5" /><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" /></svg>
);
export const PinIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="M8 3h4l-.5 5 2.5 2.5H6L8.5 8z" /><path d="M10 10.5V17" /></svg>
);
export const CloseIcon = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base(p)}><path d="m5 5 10 10M15 5 5 15" /></svg>
);
