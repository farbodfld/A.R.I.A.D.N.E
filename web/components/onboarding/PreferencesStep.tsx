"use client";

import { useEffect, useState } from "react";
import { api, type Onboarding, type Settings } from "@/lib/api";
import { Messages, useAction, type StepProps } from "./common";

export function PreferencesStep({ onChange, ready }: StepProps & { ready: boolean }) {
  const [s, setS] = useState<Settings | null>(null);
  const [times, setTimes] = useState("");
  const a = useAction();

  useEffect(() => {
    api<Settings>("/api/me/settings").then((x) => {
      setS(x);
      setTimes(x.inbox_check_times.join(", "));
    }).catch(() => undefined);
  }, []);
  if (!s) return <section className="card"><p>Loading...</p></section>;
  const num = (k: keyof Settings) => (e: { target: { value: string } }) => setS({ ...s, [k]: Number(e.target.value) });

  async function save(finish: boolean) {
    const body = { ...s, inbox_check_times: times.split(",").map((x) => x.trim()).filter(Boolean) };
    const r = await a.run(() => api<Settings>("/api/me/settings", { method: "PATCH", body }), finish ? undefined : "Saved.");
    if (!r) return;
    setS(r);
    if (finish) {
      const o = await a.run(() => api<Onboarding>("/api/onboarding/finish", { method: "POST" }), "All set. ARIADNE is ready.");
      if (o) onChange();
    }
  }

  return (
    <section className="card">
      <h2>How ARIADNE works for you</h2>
      <fieldset>
        <legend>Where you review and approve</legend>
        {([
          ["web", "Web", "Everything here in the browser, on this computer."],
          ["telegram", "Telegram", "Decisions come to your own Telegram bot, so you can approve from your phone."],
          ["hybrid", "Both", "Here while you are at the computer; switch on Away and everything goes to Telegram."],
        ] as const).map(([v, n, d]) => (
          <label key={v} className="check">
            <input type="radio" name="mode" checked={s.mode === v} onChange={() => setS({ ...s, mode: v })} />
            <span><strong>{n}</strong>: {d}</span>
          </label>
        ))}
        {s.mode !== "web" && <p className="hint">You will link your Telegram bot when that part of ARIADNE is ready (README, Telegram).</p>}
      </fieldset>

      <fieldset>
        <legend>Daily routine</legend>
        <div className="grid2">
          <label>Timezone<input value={s.timezone} onChange={(e) => setS({ ...s, timezone: e.target.value })} /></label>
          <label>Morning run<input value={s.morning_run_time} onChange={(e) => setS({ ...s, morning_run_time: e.target.value })} placeholder="08:00" /></label>
          <label>Inbox checks<input value={times} onChange={(e) => setTimes(e.target.value)} placeholder="08:00, 14:00, 17:00, 20:00" /></label>
          <label>First emails per day<input type="number" min={0} max={100} value={s.daily_email_limit} onChange={num("daily_email_limit")} /></label>
          <label>Minimum fit score<input type="number" min={0} max={100} value={s.min_fit_score} onChange={num("min_fit_score")} />
            <span className="hint">No emails for positions below this score. Below 35 a position is not tracked at all.</span></label>
          <label>Days between reminders<input type="number" min={3} max={60} value={s.reminder_spacing_days} onChange={num("reminder_spacing_days")} /></label>
          <label>Reminders per position<input type="number" min={0} max={4} value={s.max_reminders} onChange={num("max_reminders")} /></label>
          <label>Daily model budget (USD)<input type="number" min={0} max={100} step={0.5} value={s.daily_budget_usd} onChange={num("daily_budget_usd")} />
            <span className="hint">ARIADNE stops model calls for the day when this is reached. 0 means no limit.</span></label>
        </div>
      </fieldset>

      <fieldset>
        <legend>University portals</legend>
        <label className="check">
          <input type="radio" name="portal" checked={s.portal_fill_mode === "browser"} onChange={() => setS({ ...s, portal_fill_mode: "browser" })} />
          <span><strong>A. ARIADNE fills the portal</strong> in a browser window you can watch, and stops before Submit. Uses your API key.</span>
        </label>
        <label className="check">
          <input type="radio" name="portal" checked={s.portal_fill_mode === "claude_session"} onChange={() => setS({ ...s, portal_fill_mode: "claude_session" })} />
          <span><strong>B. Your Claude session fills it</strong> with Claude in Chrome, using your Claude subscription (no API cost). One time setup (README, Portals).</span>
        </label>
        <p className="hint">You always press Submit yourself. You can switch any time.</p>
      </fieldset>

      <Messages error={a.error} notice={a.notice} />
      <div className="row">
        <button className="secondary" onClick={() => save(false)} disabled={a.busy}>Save</button>
        <button onClick={() => save(true)} disabled={a.busy || !ready}>Save and finish</button>
      </div>
      {!ready && <p className="hint">Finish the earlier steps to complete onboarding.</p>}
    </section>
  );
}
