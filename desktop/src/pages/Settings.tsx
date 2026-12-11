import { useEffect, useState } from "react";
import { api, canPickFolder, pickFolder, useResource, type SettingsData, type Status } from "../api";

type Props = { status: Status | null; onChanged: () => void };

export default function SettingsPage({ status, onChanged }: Props) {
  const remote = useResource(api.settings, []);
  const [s, setS] = useState<SettingsData | null>(null);
  const [root, setRoot] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (remote.data) {
      setS(remote.data);
      setRoot(remote.data.root);
    }
  }, [remote.data]);

  if (!s) return <section className="page narrow"><p className="muted">Loading settings…</p></section>;

  const save = async (patch: Partial<SettingsData> & { auto_threshold?: boolean }) => {
    setErr(null);
    try {
      setS(await api.saveSettings(patch));
      setMsg("Saved. Regrouping with the new settings.");
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const changeRoot = async (path: string) => {
    setErr(null);
    try {
      await api.setWorkspace(path);
      setMsg(`Now watching ${path}`);
      remote.reload();
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const autoThreshold = s.similarity_threshold === null;

  return (
    <section className="page narrow settings">
      <h1>Settings</h1>

      <fieldset>
        <legend>Workspace folder</legend>
        <p className="muted">SEFS only ever touches files inside this folder. Use a dedicated folder, not your whole Documents.</p>
        <form className="row" onSubmit={(e) => { e.preventDefault(); changeRoot(root); }}>
          <input value={root} onChange={(e) => setRoot(e.target.value)} aria-label="Workspace path" />
          {canPickFolder() && (
            <button type="button" className="btn" onClick={async () => { const p = await pickFolder(); if (p) { setRoot(p); changeRoot(p); } }}>
              Choose…
            </button>
          )}
          <button className="btn primary" type="submit" disabled={root === s.root}>Watch this folder</button>
        </form>
      </fieldset>

      <fieldset>
        <legend>Organizing</legend>
        <label className="toggle">
          <input type="checkbox" checked={s.auto_organize} onChange={(e) => save({ auto_organize: e.target.checked })} />
          <span>Move files automatically<small>Off: SEFS only suggests moves on the Overview page.</small></span>
        </label>
        <label className="toggle">
          <input type="checkbox" checked={s.dry_run} onChange={(e) => save({ dry_run: e.target.checked })} />
          <span>Preview mode<small>Plan everything, move nothing. Good for trying SEFS on real files.</small></span>
        </label>
      </fieldset>

      <fieldset>
        <legend>Grouping</legend>
        <label className="toggle">
          <input type="checkbox" checked={autoThreshold}
            onChange={(e) => save(e.target.checked ? { auto_threshold: true } : { similarity_threshold: status?.threshold ?? 0.3 })} />
          <span>Choose how strict to be automatically
            <small>Currently {status?.threshold?.toFixed(2) ?? "–"}, derived from how similar your documents are overall.</small></span>
        </label>
        {!autoThreshold && (
          <label className="field">
            <span>Similarity needed to share a folder: {s.similarity_threshold?.toFixed(2)}</span>
            <input type="range" min={0.05} max={0.8} step={0.01} value={s.similarity_threshold ?? 0.3}
              onChange={(e) => setS({ ...s, similarity_threshold: Number(e.target.value) })}
              onMouseUp={() => save({ similarity_threshold: s.similarity_threshold })}
              onKeyUp={() => save({ similarity_threshold: s.similarity_threshold })} />
            <small className="muted">Lower makes fewer, broader folders. Higher makes more, tighter ones.</small>
          </label>
        )}
        <label className="field">
          <span>Smallest folder: {s.min_cluster_size} documents</span>
          <input type="range" min={1} max={10} step={1} value={s.min_cluster_size}
            onChange={(e) => save({ min_cluster_size: Number(e.target.value) })} />
        </label>
        <label className="field">
          <span>Stickiness: {s.hysteresis_margin.toFixed(2)}</span>
          <input type="range" min={0} max={0.3} step={0.01} value={s.hysteresis_margin}
            onChange={(e) => setS({ ...s, hysteresis_margin: Number(e.target.value) })}
            onMouseUp={() => save({ hysteresis_margin: s.hysteresis_margin })}
            onKeyUp={() => save({ hysteresis_margin: s.hysteresis_margin })} />
          <small className="muted">How much better another folder must fit before a file moves. Stops files hopping back and forth.</small>
        </label>
      </fieldset>

      <fieldset>
        <legend>Understanding documents</legend>
        <label className="field">
          <span>Model</span>
          <select value={s.embedder} onChange={(e) => save({ embedder: e.target.value })}>
            <option value="auto">Best available</option>
            <option value="transformer">Sentence transformer (needs sentence-transformers installed)</option>
            <option value="lexical">Keyword based (fast, no download)</option>
          </select>
          <small className="muted">In use: {status?.embedder}. Everything runs on this computer; no document leaves it.</small>
        </label>
        <label className="field">
          <span>Folders to leave alone (one per line, relative to the workspace)</span>
          <textarea rows={3} defaultValue={s.excluded_dirs.join("\n")}
            onBlur={(e) => save({ excluded_dirs: e.target.value.split("\n").map((x) => x.trim()).filter(Boolean) })} />
        </label>
      </fieldset>

      {msg && <p className="note" role="status">{msg}</p>}
      {err && <p className="error-text" role="alert">{err}</p>}
    </section>
  );
}
