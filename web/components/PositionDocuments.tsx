"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, upload, type PositionDocument } from "@/lib/api";

const KIND = { statement: "Personal statement", proposal: "Research proposal", template: "University template" };

function Revise({ pid, doc, onDone }: { pid: number; doc: PositionDocument; onDone: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go() {
    setBusy(true);
    setError(null);
    try {
      const out = await api<PositionDocument>(`/api/positions/${pid}/documents/${doc.id}/revise`, {
        method: "POST", body: { instruction: text },
      });
      setOpen(false);
      setText("");
      onDone(`${out.label} is ready. It replaced the earlier version on emails waiting for review.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }
  if (!open) return <button className="link" onClick={() => setOpen(true)}>Ask for changes</button>;
  return (
    <div className="edit">
      <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder='What to change, e.g. "shorter, and say more about my dissertation"' />
      {error && <p role="alert" className="error">{error}</p>}
      <div className="row">
        <button onClick={go} disabled={busy || text.trim().length < 3}>{busy ? "Writing..." : "Make a new version"}</button>
        <button className="secondary" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  );
}

export function PositionDocuments({ pid }: { pid: number }) {
  const [rows, setRows] = useState<PositionDocument[]>([]);
  const [kind, setKind] = useState<"statement" | "proposal" | "template">("statement");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    api<PositionDocument[]>(`/api/positions/${pid}/documents`).then(setRows).catch(() => setRows([]));
  }, [pid]);
  useEffect(() => {
    load();
  }, [load]);

  async function write(k: "statement" | "proposal") {
    setError(null);
    try {
      await api(`/api/positions/${pid}/documents/write`, { method: "POST", body: { kind: k } });
      setNotice(`Writing the ${k}. It appears here in a minute or two, and you get a notification.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }

  async function send(file: File | undefined) {
    if (!file) return;
    setError(null);
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    try {
      const out = await upload<PositionDocument>(`/api/positions/${pid}/documents`, form);
      setNotice(kind === "template"
        ? "Template saved. Statements and proposals for this position will follow it."
        : `${out.label} saved. It replaced ARIADNE's version on emails waiting for review.`);
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Upload failed.");
    }
  }

  return (
    <details open={rows.length > 0}>
      <summary>Statements and proposals ({rows.length})</summary>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
      {rows.length > 0 && (
        <ul className="plain">
          {rows.map((d) => (
            <li key={d.id}>
              <a href={`/api/documents/${d.id}/file`}>{d.filename}</a> <span className="hint">{d.label}</span>
              {d.revisable && d.content_type === "application/pdf" && (
                <Revise pid={pid} doc={d} onDone={(m) => { setNotice(m); load(); }} />
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <button className="secondary" onClick={() => write("statement")}>Write a statement</button>
        <button className="secondary" onClick={() => write("proposal")}>Write a proposal</button>
      </div>
      <div className="row">
        <label>
          Upload
          <select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            {Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{k === "template" ? v : `Your own ${v.toLowerCase()}`}</option>)}
          </select>
        </label>
        <input type="file" aria-label="Document file" accept=".pdf,.docx,.doc,.png,.jpg,.jpeg"
          onChange={(e) => send(e.target.files?.[0])} />
      </div>
      <p className="hint">
        A university template (PDF or Word) is followed when ARIADNE writes for this position. A new version replaces
        the earlier one on emails of this position waiting for your review.
      </p>
    </details>
  );
}
