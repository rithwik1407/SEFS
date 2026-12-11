import { polygonHull } from "d3-polygon";
import { select } from "d3-selection";
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, useResource, type FileNode, type Status } from "../api";
import { FALLBACK_HUE, entropyWords, folderColors, pct } from "../util";

type Props = {
  version: number;
  selected: number | null;
  onSelect: (id: number | null) => void;
  status: Status | null;
};

type Placed = FileNode & { px: number; py: number };

const W = 1000;
const H = 700;
const PAD = 90;
const R = 7;

/** Spread overlapping points a little so every document stays clickable. */
function relax(points: Placed[], minDist = R * 2.6, iterations = 60) {
  for (let it = 0; it < iterations; it++) {
    let moved = false;
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const a = points[i], b = points[j];
        let dx = b.px - a.px, dy = b.py - a.py;
        let d = Math.hypot(dx, dy);
        if (d >= minDist) continue;
        if (d < 0.01) {
          dx = Math.cos(i + j);
          dy = Math.sin(i + j);
          d = 1;
        }
        const push = (minDist - d) / 2;
        a.px -= (dx / d) * push; a.py -= (dy / d) * push;
        b.px += (dx / d) * push; b.py += (dy / d) * push;
        moved = true;
      }
    }
    if (!moved) break;
  }
}

/** A soft region around a folder's documents: convex hull, rounded by a fat stroke. */
function regionPath(pts: [number, number][]): string {
  if (pts.length === 0) return "";
  if (pts.length < 3) {
    // a capsule through 1-2 points
    const [a, b = a] = pts;
    return `M${a[0]},${a[1]}L${b[0] + 0.01},${b[1]}`;
  }
  const hull = polygonHull(pts) ?? pts;
  return "M" + hull.map((p) => p.join(",")).join("L") + "Z";
}

export default function MapPage({ version, selected, onSelect, status }: Props) {
  const { data, error } = useResource(api.graph, [version]);
  const svgRef = useRef<SVGSVGElement>(null);
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown>>();
  const [transform, setTransform] = useState<ZoomTransform>(zoomIdentity);
  const [hover, setHover] = useState<{ p: Placed; x: number; y: number } | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [focusFolder, setFocusFolder] = useState<number | null>(null);

  useEffect(() => {
    if (!svgRef.current) return;
    const z = zoom<SVGSVGElement, unknown>()
      .scaleExtent([0.5, 6])
      .on("zoom", (e) => setTransform(e.transform));
    zoomRef.current = z;
    select(svgRef.current).call(z).on("dblclick.zoom", null);
  }, [data !== null]);

  const colors = useMemo(() => folderColors(data?.folders ?? []), [data]);

  const placed = useMemo<Placed[]>(() => {
    if (!data) return [];
    const pts = data.files
      .filter((f) => f.status === "ready")
      .map((f) => ({ ...f, px: PAD + ((f.x + 1) / 2) * (W - 2 * PAD), py: PAD + ((1 - (f.y + 1) / 2)) * (H - 2 * PAD) }));
    relax(pts);
    return pts;
  }, [data]);

  const byId = useMemo(() => new Map(placed.map((p) => [p.id, p])), [placed]);

  const regions = useMemo(() => {
    if (!data) return [];
    return data.folders
      .map((fo) => {
        const members = placed.filter((p) => (p.target_folder_id ?? p.folder_id) === fo.id);
        const pts = members.map((m) => [m.px, m.py] as [number, number]);
        const cx = pts.reduce((s, p) => s + p[0], 0) / (pts.length || 1);
        const top = Math.min(...pts.map((p) => p[1]));
        return { folder: fo, members, d: regionPath(pts), cx, top, color: colors.get(fo.id) ?? FALLBACK_HUE };
      })
      .filter((r) => r.members.length > 0);
  }, [data, placed, colors]);

  const resetView = () => {
    if (svgRef.current && zoomRef.current) select(svgRef.current).call(zoomRef.current.transform, zoomIdentity);
  };

  if (error) return <section className="page"><p className="error-text">Couldn't load the map: {error}</p></section>;
  if (!data) return <section className="page"><p className="muted">Loading the map…</p></section>;

  const m = status?.metrics;
  const showLabels = transform.k >= 1.6;
  const dim = (folderId: number | null) => focusFolder !== null && folderId !== focusFolder;

  return (
    <section className="map-page">
      <header className="map-head">
        <div>
          <h1>{placed.length === 0 ? "Nothing to map yet" : `${placed.length} documents, ${regions.length} folders`}</h1>
          {m && m.files > 0 && (
            <p className="muted">
              Workspace is {entropyWords(m.entropy)}: entropy {m.entropy.toFixed(2)}
              {m.misplaced > 0 ? `, ${m.misplaced} waiting to be moved` : ""}.
            </p>
          )}
        </div>
        <button className="btn ghost" onClick={resetView}>Reset view</button>
      </header>

      {placed.length === 0 ? (
        <div className="empty">
          <p>Drop PDF or text files into</p>
          <p className="path">{status?.root ?? "your workspace folder"}</p>
          <p className="muted">They appear here as soon as they are read, grouped by what they are about.</p>
        </div>
      ) : (
        <div className="map-wrap" ref={wrapRef}>
          <svg ref={svgRef} className="map" viewBox={`0 0 ${W} ${H}`} role="img"
            aria-label="Semantic map of documents" onClick={(e) => e.target === svgRef.current && onSelect(null)}>
            <g transform={transform.toString()}>
              {regions.map((r) => (
                <path key={`r${r.folder.id}`} d={r.d} className="region"
                  style={{ fill: r.color, stroke: r.color, opacity: dim(r.folder.id) ? 0.04 : undefined }} />
              ))}
              {data.edges.map((e) => {
                const a = byId.get(e.source), b = byId.get(e.target);
                if (!a || !b) return null;
                const hot = selected !== null && (e.source === selected || e.target === selected);
                return (
                  <line key={`${e.source}-${e.target}`} x1={a.px} y1={a.py} x2={b.px} y2={b.py}
                    className={hot ? "edge hot" : "edge"} strokeWidth={0.5 + e.similarity * 2.5 / transform.k} />
                );
              })}
              {placed.map((p) => {
                const fid = p.target_folder_id ?? p.folder_id;
                const c = colors.get(fid ?? -1) ?? FALLBACK_HUE;
                const isSel = p.id === selected;
                return (
                  <g key={p.id} transform={`translate(${p.px},${p.py})`} className="node"
                    opacity={dim(fid) ? 0.25 : 1}
                    tabIndex={0} role="button" aria-label={`${p.name}, ${p.target_folder ?? "unsorted"}`}
                    onClick={(e) => { e.stopPropagation(); onSelect(p.id); }}
                    onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(p.id)}
                    onMouseEnter={(e) => {
                      const r = wrapRef.current?.getBoundingClientRect();
                      if (r) setHover({ p, x: e.clientX - r.left, y: e.clientY - r.top });
                    }}
                    onMouseLeave={() => setHover(null)}>
                    {isSel && <circle r={(R + 6) / Math.sqrt(transform.k)} className="sel-ring" style={{ stroke: c }} />}
                    <circle r={R / Math.sqrt(transform.k)} style={p.misplaced
                      ? { fill: "var(--paper)", stroke: c, strokeWidth: 2.2 / Math.sqrt(transform.k) }
                      : { fill: c }} />
                    {p.pinned && <rect x={R * 0.6} y={-R * 1.4} width={4} height={4} className="pin-mark" />}
                    {(showLabels || isSel) && (
                      <text x={R + 5} y={4} className="node-label" style={{ fontSize: 12 / transform.k }}>{p.name}</text>
                    )}
                  </g>
                );
              })}
              {regions.map((r) => (
                <text key={`l${r.folder.id}`} x={r.cx} y={r.top - 28} className="region-label"
                  style={{ fill: r.color, fontSize: 15 / Math.sqrt(transform.k), opacity: dim(r.folder.id) ? 0.3 : 1 }}
                  textAnchor="middle">
                  {r.folder.name}
                </text>
              ))}
            </g>
          </svg>

          {hover && (
            <div className="hovercard" style={{ left: hover.x, top: hover.y }}>
              <strong>{hover.p.name}</strong>
              <span>
                {hover.p.misplaced ? `Moving to ${hover.p.target_folder}` : hover.p.folder ?? "Root folder"}
                {hover.p.pinned ? ", pinned by you" : ""}
              </span>
              <span className="muted">fit {pct(hover.p.similarity)}</span>
            </div>
          )}

          <ul className="legend" aria-label="Folders">
            {regions.map((r) => (
              <li key={r.folder.id}>
                <button className={focusFolder === r.folder.id ? "on" : ""}
                  onClick={() => setFocusFolder(focusFolder === r.folder.id ? null : r.folder.id)}>
                  <i style={{ background: r.color }} />
                  <span>{r.folder.name}</span>
                  <em>{r.members.length}</em>
                </button>
              </li>
            ))}
            <li className="legend-note">Hollow dots are about to move. A small square means you pinned it.</li>
          </ul>
        </div>
      )}
    </section>
  );
}
