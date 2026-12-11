import { motion } from "framer-motion";
import { useMemo, useState } from "react";
import { api, useResource, type ActivityEvent, type Status } from "../api";
import TiltCard from "../components/TiltCard";
import EntropyOrb from "../three/EntropyOrb";
import { useTheme } from "../theme";
import { ago, entropyWords, folderColors, pct } from "../util";

const stagger = { show: { transition: { staggerChildren: 0.07, delayChildren: 0.1 } } };
const rise = { hide: { opacity: 0, y: 24, rotateX: -12 }, show: { opacity: 1, y: 0, rotateX: 0, transition: { type: "spring" as const, stiffness: 220, damping: 24 } } };

type Props = {
  version: number;
  status: Status | null;
  feed: ActivityEvent[];
  onSelect: (id: number) => void;
  onChanged: () => void;
};

function Trend({ values }: { values: number[] }) {
  const id = useMemo(() => `tg${Math.random().toString(36).slice(2)}`, []);
  if (values.length < 2) return <p className="muted">The trend appears after a few changes.</p>;
  const w = 520, h = 120, pad = 8;
  const x = (i: number) => pad + (i / (values.length - 1)) * (w - 2 * pad);
  const y = (v: number) => pad + (1 - v) * (h - 2 * pad);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  return (
    <svg className="trend" viewBox={`0 0 ${w} ${h}`} role="img"
      aria-label={`Entropy went from ${values[0].toFixed(2)} to ${values[values.length - 1].toFixed(2)}`}>
      <line x1={pad} x2={w - pad} y1={y(0)} y2={y(0)} className="trend-base" />
      <text x={pad} y={y(0) - 4} className="trend-tick">order</text>
      <text x={pad} y={y(1) + 12} className="trend-tick">chaos</text>
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor="var(--signal)" stopOpacity="0.35" />
          <stop offset="1" stopColor="var(--signal)" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${d}L${x(values.length - 1)},${y(0)}L${x(0)},${y(0)}Z`} fill={`url(#${id})`} />
      <motion.path d={d} className="trend-line" initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.2, ease: "easeOut" }} />
      <circle cx={x(values.length - 1)} cy={y(values[values.length - 1])} r={4} className="trend-dot" />
    </svg>
  );
}

export default function Overview({ version, status, feed, onSelect, onChanged }: Props) {
  const history = useResource(api.history, [version]);
  const folders = useResource(api.folders, [version]);
  const plan = useResource(api.plan, [version]);
  const events = useResource(() => api.events(12), [version]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const m = status?.metrics;
  const { theme } = useTheme();
  const colors = folderColors(folders.data ?? [], theme);
  const orbColors = (folders.data ?? []).map((f) => colors.get(f.id)!).filter(Boolean);
  const recent = (feed.length ? feed : events.data ?? []).slice(0, 10);

  const run = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      setMsg(done);
      onChanged();
      plan.reload();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const moves = plan.data?.moves ?? [];
  const renames = plan.data?.renames ?? [];

  return (
    <section className="page">
      <header className="overview-hero">
        <div className="hero-text">
          {m && m.files > 0 ? (
            <>
              <h1 className="statement">{m.files} documents, {entropyWords(m.entropy)}.</h1>
              <p className="lede">
                Semantic entropy is <strong>{m.entropy.toFixed(2)}</strong> on a scale from 0 (every file clearly where
                it belongs) to 1 (nothing is). {m.misplaced > 0
                  ? `${m.misplaced} file${m.misplaced > 1 ? "s are" : " is"} in the wrong folder right now.`
                  : "No file is in the wrong folder."}{" "}
                Average ambiguity of placements: {pct(m.uncertainty)}.
              </p>
              <p className="muted small">Each particle colour is one folder. Ordered files sit in tight clusters; disorder scatters them.</p>
            </>
          ) : (
            <>
              <h1 className="statement">An empty workspace.</h1>
              <p className="lede">Add PDF or text files and SEFS will read and sort them by what they are about.</p>
            </>
          )}
        </div>
        <EntropyOrb entropy={m && m.files > 0 ? m.entropy : 1} colors={orbColors} theme={theme} />
      </header>

      <motion.div className="grid-2" initial="hide" animate="show" variants={stagger}>
        <TiltCard className="block" variants={rise}>
          <h2>Entropy over time</h2>
          <Trend values={(history.data ?? []).map((h) => h.entropy)} />
        </TiltCard>

        <TiltCard className="block" variants={rise}>
          <h2>Waiting to be applied</h2>
          {moves.length === 0 && renames.length === 0 ? (
            <p className="muted">Nothing. Every file is where SEFS would put it.</p>
          ) : (
            <>
              <ul className="plan">
                {renames.map((r) => <li key={`r${r.folder_id}`}>Rename “{r.from}” to “{r.to}”</li>)}
                {moves.slice(0, 6).map((mv) => (
                  <li key={mv.file_id}><button className="link" onClick={() => onSelect(mv.file_id)}>{mv.name}</button>
                    {" "}to {mv.to?.split("/")[0]}</li>
                ))}
                {moves.length > 6 && <li className="muted">and {moves.length - 6} more</li>}
              </ul>
              <button className="btn primary" disabled={busy || status?.dry_run}
                onClick={() => run(api.organize, "Done. Files moved.")}>
                Move {moves.length} file{moves.length === 1 ? "" : "s"}
              </button>
              {status?.dry_run && <p className="muted">Preview mode is on, so nothing will be moved.</p>}
            </>
          )}
          <div className="row">
            <button className="btn ghost" disabled={busy} onClick={() => run(api.undo, "Last organization undone. Auto-organize is paused.")}>
              Undo last organization
            </button>
            <button className="btn ghost" disabled={busy} onClick={() => run(api.scan, "Rescanning the workspace.")}>
              Rescan folder
            </button>
          </div>
          {msg && <p className="note">{msg}</p>}
        </TiltCard>

        <TiltCard className="block" variants={rise}>
          <h2>Folders</h2>
          <ul className="folder-bars">
            {(folders.data ?? []).map((fo) => (
              <li key={fo.id}>
                <i style={{ background: colors.get(fo.id) }} />
                <span className="name">{fo.name}</span>
                <span className="count">{fo.file_count}</span>
                <span className="bar" aria-label={`cohesion ${pct(fo.cohesion)}`}>
                  <b style={{ width: pct(Math.max(0, fo.cohesion)), background: colors.get(fo.id) }} />
                </span>
              </li>
            ))}
          </ul>
          <p className="muted small">Bar length shows how closely a folder's documents agree with each other.</p>
        </TiltCard>

        <TiltCard className="block" variants={rise}>
          <h2>Recent activity</h2>
          <ul className="feed compact">
            {recent.map((e) => (
              <li key={e.id} className={e.source}>
                <span>{e.file_id ? <button className="link" onClick={() => onSelect(e.file_id!)}>{e.message}</button> : e.message}</span>
                <time>{ago(e.created_at)}</time>
              </li>
            ))}
            {recent.length === 0 && <li className="muted">Nothing has happened yet.</li>}
          </ul>
        </TiltCard>
      </motion.div>
    </section>
  );
}
