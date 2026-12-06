"use client";

import { useEffect, useRef, useState } from "react";
import { api, upload, type Doc } from "@/lib/api";
import { formatBytes } from "@/lib/text";
import { Messages, useAction, type StepProps } from "./common";

export const KINDS: [string, string][] = [
  ["cv", "CV"],
  ["transcript", "Transcript"],
  ["certificate", "Degree certificate"],
  ["english_test", "English test result"],
  ["writing_sample", "Writing sample"],
  ["other", "Other"],
];
const kindName = (k: string) => KINDS.find(([v]) => v === k)?.[1] ?? k;

export function DocumentsStep({ onChange }: StepProps) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [kind, setKind] = useState("cv");
  const [label, setLabel] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const a = useAction();

  const load = () => api<Doc[]>("/api/documents").then(setDocs).catch(() => undefined);
  useEffect(() => {
    load();
  }, []);

  async function send() {
    const f = file.current?.files?.[0];
    if (!f) return a.setError("Choose a file first.");
    if (f.size > 15 * 1024 * 1024) return a.setError("The file is larger than 15 MB. Save a smaller PDF and try again.");
    const form = new FormData();
    form.append("kind", kind);
    form.append("label", label);
    form.append("file", f);
    const r = await a.run(() => upload<Doc>("/api/documents", form), "Uploaded and stored encrypted.");
    if (r) {
      setLabel("");
      if (file.current) file.current.value = "";
      await load();
      onChange();
    }
  }

  async function remove(d: Doc) {
    if (!window.confirm(`Delete ${d.label}? This cannot be undone.`)) return;
    await a.run(() => api(`/api/documents/${d.id}`, { method: "DELETE" }));
    await load();
    onChange();
  }

  async function makeCurrent(d: Doc) {
    await a.run(() => api(`/api/documents/${d.id}/current`, { method: "POST" }));
    await load();
  }

  return (
    <section className="card">
      <h2>Your documents</h2>
      <p>
        Upload your CV, transcripts and degree certificates, plus an English test result if you have one. ARIADNE reads
        your CV to build your profile, and attaches these real files when a supervisor asks for them (always with your
        approval). Files are encrypted on this computer. PDF is best; Word, PNG and JPEG also work.
      </p>
      <div className="row">
        <label>
          Type
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map(([v, n]) => <option key={v} value={v}>{n}</option>)}
          </select>
        </label>
        <label className="grow">
          Name (optional)
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. MSc transcript" />
        </label>
      </div>
      <input type="file" ref={file} accept=".pdf,.docx,.doc,.png,.jpg,.jpeg" aria-label="File" />
      <Messages error={a.error} notice={a.notice} />
      <button onClick={send} disabled={a.busy}>{a.busy ? "Uploading..." : "Upload"}</button>

      {docs.length > 0 && (
        <table className="list">
          <thead><tr><th>Type</th><th>Name</th><th>Size</th><th /></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>{kindName(d.kind)}{d.kind === "cv" && d.is_current && <span className="tag">in use</span>}</td>
                <td><a href={`/api/documents/${d.id}/file`}>{d.label}</a></td>
                <td>{formatBytes(d.size_bytes)}</td>
                <td className="actions-cell">
                  {d.kind === "cv" && !d.is_current && <button className="link" onClick={() => makeCurrent(d)}>Use this CV</button>}
                  <button className="link danger" onClick={() => remove(d)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
