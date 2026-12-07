"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type PortalItem, type PortalKit, type PortalOverview } from "@/lib/api";

const OPEN = ["queued", "opening", "waiting_user", "filling", "ready_for_submit"];

function when(p: PortalItem) {
  if (!p.deadline) return "rolling";
  return `${p.deadline}${p.days_left !== null ? ` (${p.days_left} days left)` : ""}`;
}

export function PortalCard({ p, mode, away, viewUrl, onChange }: {
  p: PortalItem; mode: PortalOverview["mode"]; away: boolean; viewUrl: string; onChange: (m?: string) => void;
}) {
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(path: string, body?: unknown, confirmText?: string, done?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/api/portals/${p.id}/${path}`, { method: "POST", body });
      onChange(done);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  const filling = p.fill_status && OPEN.includes(p.fill_status);
  return (
    <article className="card" aria-label={`Portal ${p.id}`}>
      <header>
        <strong>#{p.id} {p.title}</strong>
        <div className="hint">{p.university} · deadline {when(p)}{p.score !== null ? ` · score ${p.score}` : ""}
          {p.invited ? " · the supervisor said to apply" : ""}</div>
      </header>
      {p.cap && <p className={p.cap.full ? "error" : "hint"}>Programme cap: {p.cap.name}, at most {p.cap.max}
        {p.cap.full ? " (reached: do not apply)" : ""}</p>}
      {p.issues.length > 0 && <ul className="issues">{p.issues.map((x, i) => <li key={i}>⚠️ {x}</li>)}</ul>}
      {error && <p role="alert" className="error">{error}</p>}
      {p.status === null && (
        <div className="row">
          <button onClick={() => act("pack", undefined, undefined, `Pack #${p.id} is ready.`)} disabled={busy}>Prepare pack</button>
          {p.link && <a href={p.link} target="_blank" rel="noreferrer">Advert</a>}
        </div>
      )}
      {p.status === "packed" && (
        <>
          {mode === "claude_session" ? (
            <p>In your Claude portal session, type <code>portal {p.id}</code>.</p>
          ) : away ? (
            <p className="hint">You are away: the pack is ready for when you are back at the laptop.</p>
          ) : filling ? (
            <div className="notice" role="status">
              <p>{p.fill_message}</p>
              <p><a href={viewUrl} target="_blank" rel="noreferrer">Open the portal window</a></p>
              <div className="row">
                {p.fill_status !== "queued" && p.fill_status !== "opening" && (
                  <button onClick={() => act("continue")} disabled={busy || p.fill_status === "filling"}>
                    {p.fill_status === "filling" ? "Filling..." : "Continue"}
                  </button>
                )}
                <button className="secondary" onClick={() => act("stop")} disabled={busy}>Stop and close the window</button>
              </div>
            </div>
          ) : (
            <div className="row">
              <button onClick={() => act("fill")} disabled={busy}>Fill with ARIADNE</button>
              {p.fill_message && <span className="hint">{p.fill_message}</span>}
            </div>
          )}
          <div className="row">
            <input aria-label="Reference" placeholder="Reference (optional)" value={ref} onChange={(e) => setRef(e.target.value)} />
            <button className="secondary" disabled={busy}
              onClick={() => act("submitted", { reference: ref || null },
                `Record that you pressed Submit for #${p.id}?`, `#${p.id} is recorded as submitted.`)}>
              I submitted
            </button>
            <button className="secondary danger" disabled={busy}
              onClick={() => act("skip", undefined, `Not applying through this portal? No more reminders for #${p.id}.`)}>
              Not applying
            </button>
          </div>
        </>
      )}
      {p.status === "submitted" && <p className="notice">✅ Submitted {p.submitted_on}{p.reference ? ` (reference ${p.reference})` : ""}.</p>}
    </article>
  );
}

function Kit() {
  const [kit, setKit] = useState<PortalKit | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function load() {
    try {
      setKit(await api<PortalKit>("/api/portals/kit"));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }
  return (
    <details>
      <summary>Set up your Claude portal session (option B, once)</summary>
      <ol>
        <li>In Claude, create a Project (any name, e.g. &quot;Find PhD&quot;).</li>
        <li>Paste the project instructions below into the Project&apos;s instructions.</li>
        <li>Add the portal-apply skill (download it below, then upload it as a skill).</li>
        <li>Connect the folder <code>{kit?.portals_folder || "data/portals/u…"}</code> (inside your ARIADNE folder) to the session.</li>
        <li>Turn on Claude in Chrome. Then type <code>portal 301</code> for each pack.</li>
      </ol>
      {error && <p role="alert" className="error">{error}</p>}
      {!kit ? <button className="secondary" onClick={load}>Show the kit</button> : (
        <>
          <p className="hint">Also saved in <code>{kit.folder}</code>.</p>
          <h4>Project instructions</h4>
          <pre className="email">{kit.instructions}</pre>
          <p><a className="button" href="/api/portals/kit/portal-apply.zip">Download the portal-apply skill</a></p>
        </>
      )}
    </details>
  );
}

export function Portals() {
  const router = useRouter();
  const [data, setData] = useState<PortalOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    api<PortalOverview>("/api/portals").then(setData).catch((e) => {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
    });
  }, [router]);
  useEffect(() => {
    load();
    const t = setInterval(load, 5000);           // the browser window's status changes on its own
    return () => clearInterval(t);
  }, [load]);

  const change = (m?: string) => {
    if (m) setNotice(m);
    load();
  };

  return (
    <>
      <header className="topbar">
        <strong>Portals</strong>
        <span><Link href="/app/positions">Positions</Link> · <Link href="/app">Dashboard</Link></span>
      </header>
      <p className="hint">
        Each pack holds the facts and files for one application. {data?.mode === "claude_session"
          ? "Your option: your own Claude session (option B)."
          : "Your option: ARIADNE fills the portal in its browser window (option A)."} You always log in and press
        Submit yourself. Change the option in <Link href="/app/onboarding?step=preferences">Set up ARIADNE, step 7</Link>.
      </p>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
      {data?.mode === "claude_session" && <Kit />}
      <h3>Ready ({data?.ready.length ?? 0})</h3>
      {data?.ready.length === 0 && <p className="hint">No pack is ready.</p>}
      {data?.ready.map((p) => <PortalCard key={p.id} p={p} mode={data.mode} away={data.away} viewUrl={data.view_url} onChange={change} />)}
      <h3>To choose ({data?.choose.length ?? 0})</h3>
      <p className="hint">Portal positions without a pack, invited ones first, then by deadline. Packs for invited and
        urgent ones are prepared every morning.</p>
      {data?.choose.map((p) => <PortalCard key={p.id} p={p} mode={data.mode} away={data.away} viewUrl={data.view_url} onChange={change} />)}
      {data && data.submitted.length > 0 && (
        <details>
          <summary>Submitted ({data.submitted.length})</summary>
          <ul className="plain">{data.submitted.map((p) => <li key={p.id}>#{p.id} {p.title} · {p.submitted_on}
            {p.reference ? ` · ${p.reference}` : ""}</li>)}</ul>
        </details>
      )}
    </>
  );
}
