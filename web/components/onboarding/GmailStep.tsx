"use client";

import { useEffect, useState } from "react";
import { api, type GmailStatus } from "@/lib/api";
import { Messages, useAction, type StepProps } from "./common";

export function GmailStep({ onChange, result }: StepProps & { result?: { ok?: boolean; error?: string } }) {
  const [st, setSt] = useState<GmailStatus | null>(null);
  const [json, setJson] = useState("");
  const a = useAction();

  const load = () => api<GmailStatus>("/api/gmail/status").then(setSt).catch(() => undefined);
  useEffect(() => {
    load();
  }, []);
  useEffect(() => {
    if (result?.error) a.setError(result.error);
    if (result?.ok) a.setNotice("Gmail connected.");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result?.error, result?.ok]);

  async function saveClient() {
    const r = await a.run(() => api<GmailStatus>("/api/gmail/client", { method: "PUT", body: { client_json: json } }),
      "OAuth client saved (encrypted). Now connect your Gmail.");
    if (r) {
      setSt(r);
      setJson("");
    }
  }
  async function readFile(f: File | undefined) {
    if (f) setJson(await f.text());
  }
  async function connect() {
    const r = await a.run(() => api<{ url: string }>("/api/gmail/connect", { method: "POST" }));
    if (r) window.location.href = r.url;
  }
  async function disconnect() {
    if (!window.confirm("Disconnect Gmail? ARIADNE will stop reading and drafting emails.")) return;
    await a.run(() => api("/api/gmail", { method: "DELETE" }), "Gmail disconnected and access revoked.");
    await load();
    onChange();
  }

  if (!st) return <section className="card"><p>Loading...</p></section>;
  return (
    <section className="card">
      <h2>Connect Gmail</h2>
      <p>
        ARIADNE reads replies from supervisors (whole threads) and prepares emails as Gmail drafts. It sends nothing
        until you approve the exact text and attachments. You connect Gmail through your own Google Cloud project, so
        no one else is involved. The README section &quot;Gmail&quot; walks through it step by step (about 10 minutes, once).
      </p>
      <ol>
        <li>In Google Cloud, create a project, enable the Gmail API, and set up the OAuth consent screen. Then <strong>publish
          the app to Production</strong> (otherwise Google disconnects you every 7 days).</li>
        <li>Create an OAuth client of type <strong>Web application</strong> with this Authorised redirect URI:
          <code className="copy">{st.redirect_uri}</code></li>
        <li>Download the client JSON and add it here, then press Connect.</li>
      </ol>

      {st.connected ? (
        <p className="notice">Connected as <strong>{st.email}</strong>.</p>
      ) : st.client_set ? (
        <p>OAuth client saved. <button onClick={connect} disabled={a.busy}>Connect Gmail</button></p>
      ) : null}

      {!st.connected && (
        <>
          <label>
            OAuth client JSON {st.client_set && "(replace)"}
            <input type="file" accept=".json,application/json" onChange={(e) => readFile(e.target.files?.[0])} aria-label="OAuth client file" />
          </label>
          <textarea rows={4} value={json} onChange={(e) => setJson(e.target.value)} placeholder='or paste it here: {"web": {"client_id": ...}}' />
          <button className={st.client_set ? "secondary" : ""} onClick={saveClient} disabled={a.busy || !json.trim()}>Save OAuth client</button>
        </>
      )}
      <Messages error={a.error} notice={a.notice} />
      {st.connected && <button className="secondary" onClick={disconnect}>Disconnect Gmail</button>}
    </section>
  );
}
