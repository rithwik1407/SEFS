import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { api, type SearchResult } from "../api";
import { pct } from "../util";

const EXAMPLES = ["notes about attention in transformers", "how to save on taxes", "interview preparation"];

function Highlight({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <>{text}</>;
  const re = new RegExp(`(${terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return <>{text.split(re).map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part))}</>;
}

export default function SearchPage({ onSelect }: { onSelect: (id: number) => void }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => input.current?.focus(), []);

  const run = async (query: string) => {
    if (!query.trim()) return;
    setLoading(true);
    setErr(null);
    try {
      setResults((await api.search(query)).results);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="page narrow">
      <h1>Search by meaning</h1>
      <form className="search" onSubmit={(e) => { e.preventDefault(); run(q); }}>
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} type="search"
          placeholder="Describe what you're looking for" aria-label="Search documents" />
        <button className="btn primary" type="submit" disabled={loading}>Search</button>
      </form>
      {results === null && (
        <p className="muted">
          Try{" "}
          {EXAMPLES.map((ex, i) => (
            <span key={ex}>
              <button className="link" onClick={() => { setQ(ex); run(ex); }}>{ex}</button>
              {i < EXAMPLES.length - 1 ? ", " : "."}
            </span>
          ))}
        </p>
      )}
      {err && <p className="error-text">{err}</p>}
      {results && results.length === 0 && <p className="muted">No document is close to that. Try describing it differently.</p>}
      <motion.ol className="results" key={results ? results.map((r) => r.id).join() : "none"} initial="hide" animate="show"
        variants={{ show: { transition: { staggerChildren: 0.06 } } }}>
        {results?.map((r, i) => (
          <motion.li key={r.id} className={i === 0 ? "top" : ""}
            variants={{ hide: { opacity: 0, y: 14, rotateX: -15 }, show: { opacity: 1, y: 0, rotateX: 0 } }}>
            <button onClick={() => onSelect(r.id)}>
              <div className="r-head">
                <strong>{r.name}</strong>
                <span className="score">{pct(Math.min(1, Math.max(0, r.score)))} match</span>
              </div>
              <p className="r-path">{r.folder ?? "Root folder"}{r.page ? `, page ${r.page}` : ""}</p>
              <div className="score-bar"><motion.b initial={{ width: 0 }} animate={{ width: `${Math.round(Math.min(1, Math.max(0, r.score)) * 100)}%` }}
                transition={{ duration: 0.6, delay: 0.1 + i * 0.05 }} /></div>
              <p className="r-snippet"><Highlight text={r.snippet} terms={r.matched_terms} /></p>
            </button>
          </motion.li>
        ))}
      </motion.ol>
    </section>
  );
}
