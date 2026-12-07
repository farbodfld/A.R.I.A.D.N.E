"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Category, type DraftItem, type DraftKind } from "@/lib/api";

function DraftCard({ d, onDone }: { d: DraftItem; onDone: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState(d);

  async function act(path: string, body?: unknown, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(true);
    setError(null);
    try {
      const out = await api<DraftItem>(`/api/drafts/${d.id}/${path}`, { method: "POST", body });
      setCurrent(out);
      if (path === "edit") setEditing(false);
      if (out.status !== "pending") onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  const x = current;
  return (
    <article className="card draft" aria-label={`Draft ${x.id}`}>
      <header>
        <strong>{x.position_title || x.subject}</strong>
        <span className="hint"> · draft #{x.id}{x.version > 1 ? ` · version ${x.version}` : ""}</span>
        <div className="hint">
          {x.university}{x.deadline ? ` · deadline ${x.deadline}` : ""}{x.score !== null ? ` · score ${x.score}` : ""}
        </div>
      </header>
      <dl className="meta">
        <dt>To</dt><dd>{x.to}</dd>
        <dt>Subject</dt><dd>{x.subject}</dd>
        <dt>Attached</dt>
        <dd>
          {x.attachments.length ? x.attachments.map((a, i) => (
            <span key={a.document_id}>{i > 0 && ", "}<a href={`/api/documents/${a.document_id}/file`}>{a.name}</a></span>
          )) : "nothing"}
        </dd>
      </dl>
      {x.attachments.some((a) => a.kind === "statement" || a.kind === "proposal") && (
        <p className="hint">
          Read the attached statement or proposal before approving. To change it, press Edit and say what to change
          (e.g. "make the statement shorter"): a new version replaces it on this email.
        </p>
      )}
      {x.notes.length > 0 && <ul className="notes">{x.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
      {x.issues.length > 0 && <ul className="issues">{x.issues.map((n, i) => <li key={i}>⚠️ {n}</li>)}</ul>}
      {x.blocked && <p className="error">⛔ {x.blocked}</p>}
      <pre className="email">{x.body}</pre>
      {editing && (
        <div className="edit">
          <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)}
            placeholder={'Write the full new email (starting with "Dear"), or say what to change, e.g. "make it shorter" or "make the statement more specific".'} />
          <div className="row">
            <button onClick={() => act("edit", { text })} disabled={busy || !text.trim()}>{busy ? "Working..." : "Apply"}</button>
            <button className="secondary" onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="error">{error}</p>}
      {x.status === "pending" ? (
        <div className="row">
          <button onClick={() => act("approve", undefined, `Send this email to ${x.to} now? This cannot be undone.`)}
            disabled={busy || !!x.blocked}>✅ Approve and send</button>
          <button className="secondary" onClick={() => { setText(""); setEditing(true); }} disabled={busy}>✏️ Edit</button>
          <button className="secondary danger" onClick={() => act("deny", undefined, "Deny this draft? No new draft will be made for it.")}
            disabled={busy}>❌ Deny</button>
        </div>
      ) : (
        <p className="notice">{x.status === "sent" ? "✅ Sent." : `This draft is ${x.status}.`}</p>
      )}
    </article>
  );
}

export function Review() {
  const router = useRouter();
  const [cats, setCats] = useState<Category[]>([]);
  const [kind, setKind] = useState<DraftKind | null>(null);
  const [drafts, setDrafts] = useState<DraftItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async (k?: DraftKind | null) => {
    try {
      const o = await api<{ categories: Category[] }>("/api/drafts/overview");
      setCats(o.categories);
      const chosen = k ?? o.categories.find((c) => c.count > 0)?.kind ?? "initial";
      setKind(chosen);
      setDrafts(await api<DraftItem[]>(`/api/drafts?kind=${chosen}`));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
    }
  }, [router]);
  useEffect(() => {
    load(null);
  }, [load]);

  async function approveAll() {
    const n = drafts.filter((d) => !d.blocked).length;
    if (!kind || !window.confirm(`Send all ${n} emails in this category now? This cannot be undone.`)) return;
    try {
      const r = await api<{ results: { id: number; ok: boolean; message: string }[] }>("/api/drafts/approve-all",
        { method: "POST", body: { kind, confirm: true } });
      setNotice(r.results.map((x) => x.message).join(" "));
      await load(kind);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }
  async function prepare() {
    try {
      await api("/api/outreach/run", { method: "POST" });
      setNotice("ARIADNE is preparing first emails for new positions. They appear here when ready.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }

  const current = cats.find((c) => c.kind === kind);
  return (
    <>
      <header className="topbar">
        <strong>Review emails</strong>
        <span><Link href="/app/positions">Positions</Link> · <Link href="/app">Dashboard</Link></span>
      </header>
      <p className="hint">Nothing is sent until you approve it. Each draft is also in your Gmail Drafts.</p>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
      <div className="row tabs" role="tablist">
        {cats.map((c, i) => (
          <button key={c.kind} role="tab" aria-selected={c.kind === kind} className={c.kind === kind ? "" : "secondary"}
            onClick={() => load(c.kind)}>
            {i + 1}. {c.title} ({c.count})
          </button>
        ))}
        <button className="secondary" onClick={prepare}>Prepare first emails now</button>
      </div>
      {drafts.length >= 2 && (
        <p><button onClick={approveAll}>✅ Approve all {drafts.length} in {current?.title}</button></p>
      )}
      {drafts.length === 0 ? (
        <p className="hint">Nothing waiting in {current?.title ?? "this category"}.</p>
      ) : (
        drafts.map((d) => <DraftCard key={`${d.id}-${d.version}`} d={d} onDone={() => load(kind)} />)
      )}
    </>
  );
}
