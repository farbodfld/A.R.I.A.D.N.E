"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  api, ApiError, type Excluded, type Mail, type Position, type PositionDetail, type PositionSummary, type RunInfo,
} from "@/lib/api";
import { MailItem } from "@/components/Inbox";
import { PositionDocuments } from "@/components/PositionDocuments";
import { band, daysLeft, FUNDING_LABEL, SITE, statusHistory } from "@/lib/positions";

type Tab = "open" | "closed" | "excluded";

function Score({ score }: { score: number | null }) {
  return <span className={`score score-${band(score)}`}>{score ?? "?"}</span>;
}

function Deadline({ p }: { p: Position }) {
  const left = daysLeft(p.deadline_date);
  if (left === null) return <span className="hint">{p.deadline_text || "Not stated"}</span>;
  return (
    <span className={left <= 7 ? "urgent" : ""}>
      {p.deadline_text || p.deadline_date} {left >= 0 ? `(${left} d)` : "(passed)"}
    </span>
  );
}

function RunStatus({ runs, onRun, busy }: { runs: RunInfo[]; onRun: () => void; busy: boolean }) {
  const active = runs.filter((r) => r.status === "queued" || r.status === "running");
  const last = runs.find((r) => r.status === "done" || r.status === "failed");
  return (
    <div className="runbar">
      <button onClick={onRun} disabled={busy || active.length > 0}>
        {active.length ? "Searching..." : "Search now"}
      </button>
      {active.map((r) => (
        <span key={r.id} className="hint">{SITE[r.kind]}: {r.status === "queued" ? "waiting for the worker" : "running"}</span>
      ))}
      {!active.length && last && (
        <span className="hint">
          Last search ({SITE[last.kind]}, {new Date(last.finished_at || last.created_at).toLocaleString()}):{" "}
          {last.status === "failed" ? <span className="error">{last.error || "failed"}</span>
            : `${last.added ?? 0} new${last.errors.length ? `, ${last.errors.length} problem(s)` : ""}`}
        </span>
      )}
    </div>
  );
}

export function Positions() {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("open");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("score");
  const [rows, setRows] = useState<Position[]>([]);
  const [excluded, setExcluded] = useState<Excluded[]>([]);
  const [summary, setSummary] = useState<PositionSummary | null>(null);
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [detail, setDetail] = useState<PositionDetail | null>(null);
  const [mails, setMails] = useState<Mail[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [sm, rs] = await Promise.all([api<PositionSummary>("/api/positions/summary"), api<RunInfo[]>("/api/discovery/runs")]);
      setSummary(sm);
      setRuns(rs);
      if (tab === "excluded") setExcluded(await api<Excluded[]>("/api/positions/excluded"));
      else setRows(await api<Position[]>(`/api/positions?state=${tab}&sort=${sort}&q=${encodeURIComponent(q)}`));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
    }
  }, [tab, sort, q, router]);

  useEffect(() => {
    const t = setTimeout(load, q ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, q]);

  const searching = runs.some((r) => r.status === "queued" || r.status === "running");
  useEffect(() => {
    if (!searching) return;
    const t = setInterval(load, 10_000);
    return () => clearInterval(t);
  }, [searching, load]);

  async function runNow() {
    setBusy(true);
    try {
      await api("/api/discovery/run", { method: "POST", body: { source: "all" } });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the search.");
    } finally {
      setBusy(false);
    }
  }
  async function open(p: Position) {
    setDetail(await api<PositionDetail>(`/api/positions/${p.id}`));
    setMails(await api<Mail[]>(`/api/emails?position_id=${p.id}`).catch(() => []));
  }
  async function toggle(d: PositionDetail) {
    const next = await api<PositionDetail>(`/api/positions/${d.id}/${d.closed ? "reopen" : "close"}`, { method: "POST", body: {} });
    setDetail(next);
    await load();
  }

  return (
    <>
      <header className="topbar">
        <strong>Positions</strong>
        <Link href="/app">Dashboard</Link>
      </header>
      {error && <p role="alert" className="error">{error}</p>}
      {summary && (
        <p className="chips">
          <span>{summary.open} open</span>
          <span className="score-green">{summary.green} strong (70+)</span>
          <span className="score-yellow">{summary.yellow} good (50 to 69)</span>
          <span className="score-orange">{summary.orange} possible (35 to 49)</span>
          <span>{summary.deadline_within_14_days} closing within 14 days</span>
        </p>
      )}
      <RunStatus runs={runs} onRun={runNow} busy={busy} />
      <div className="row tabs" role="tablist">
        {(["open", "closed", "excluded"] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "" : "secondary"} onClick={() => setTab(t)}>
            {t === "open" ? `Open${summary ? ` (${summary.open})` : ""}` : t === "closed" ? `Closed${summary ? ` (${summary.closed})` : ""}`
              : `Checked and excluded${summary ? ` (${summary.excluded})` : ""}`}
          </button>
        ))}
        {tab !== "excluded" && (
          <>
            <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search title, university, area" aria-label="Search" />
            <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
              <option value="score">Best fit first</option>
              <option value="deadline">Nearest deadline first</option>
              <option value="newest">Newest first</option>
            </select>
          </>
        )}
      </div>

      {tab === "excluded" ? (
        <table className="list">
          <thead><tr><th>Position</th><th>Why it was excluded</th></tr></thead>
          <tbody>
            {excluded.map((e) => (
              <tr key={e.id}><td>{e.link ? <a href={e.link} target="_blank" rel="noreferrer">{e.title}</a> : e.title}</td><td>{e.reason}</td></tr>
            ))}
          </tbody>
        </table>
      ) : rows.length === 0 ? (
        <p className="hint">
          {tab === "open" ? "No positions yet. ARIADNE searches every morning; press Search now to search immediately." : "No closed positions."}
        </p>
      ) : (
        <div className="split">
          <table className="list clickable">
            <thead><tr><th>Score</th><th>Position</th><th>Funding</th><th>Deadline</th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} onClick={() => open(p)} className={detail?.id === p.id ? "selected" : ""}>
                  <td><Score score={p.score} /></td>
                  <td><strong>{p.title}</strong><br /><span className="hint">{p.university} · {SITE[p.source]}{p.type ? ` · ${p.type}` : ""}</span></td>
                  <td>{FUNDING_LABEL[p.funding]}</td>
                  <td><Deadline p={p} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {detail && (
            <aside className="card detail" aria-label="Position details">
              <h2>{detail.title}</h2>
              <p className="hint">{detail.university} · {SITE[detail.source]}</p>
              <p><Score score={detail.score} /> {detail.fit_reason}</p>
              <p><strong>Funding:</strong> {FUNDING_LABEL[detail.funding]}. {detail.fit_note}</p>
              <p><strong>Deadline:</strong> <Deadline p={detail} /></p>
              {detail.supervisor_contact && <p><strong>Supervisor:</strong> {detail.supervisor_contact}</p>}
              {detail.application_route && <p><strong>How to apply:</strong> {detail.application_route} ({detail.apply_method})</p>}
              {detail.link && <p><a href={detail.link} target="_blank" rel="noreferrer">Open the advert</a></p>}
              {mails.length > 0 && (
                <details open>
                  <summary>Correspondence ({mails.length})</summary>
                  <ul className="plain mails">{mails.map((m) => <MailItem key={m.id} m={m} />)}</ul>
                </details>
              )}
              <PositionDocuments key={detail.id} pid={detail.id} />
              <details>
                <summary>History</summary>
                <ul className="plain">{statusHistory(detail.status).map((h, i) => <li key={i}><span className="hint">{h.date}</span> {h.text}</li>)}</ul>
              </details>
              <button className="secondary" onClick={() => toggle(detail)}>{detail.closed ? "Reopen" : "Close this position"}</button>
            </aside>
          )}
        </div>
      )}
    </>
  );
}
