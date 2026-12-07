"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, type Costs } from "@/lib/api";

export function AccountSettings() {
  const router = useRouter();
  const [costs, setCosts] = useState<Costs | null>(null);
  const [password, setPassword] = useState("");
  const [confirmText, setConfirmText] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Costs>("/api/costs").then(setCosts).catch((e) => {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
    });
  }, [router]);

  async function remove() {
    setError(null);
    try {
      await api("/api/me", { method: "DELETE", body: { password } });
      router.replace("/");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }

  const max = Math.max(0.0001, ...(costs?.by_day.map((d) => d.usd) || [0]));
  return (
    <>
      <header className="topbar">
        <strong>Account and costs</strong>
        <span><Link href="/app/onboarding?step=preferences">Settings</Link> · <Link href="/app">Dashboard</Link></span>
      </header>
      <section className="card">
        <h2>Model costs</h2>
        {!costs ? <p>Loading...</p> : (
          <>
            <p>Today: <strong>${costs.today_usd.toFixed(2)}</strong> of your ${costs.daily_budget_usd.toFixed(2)} daily budget.
              Last {costs.last_days} days: ${costs.total_usd.toFixed(2)} ({costs.calls} model calls).</p>
            <div className="bars" aria-label="Cost per day">
              {costs.by_day.map((d) => (
                <span key={d.date} title={`${d.date}: $${d.usd.toFixed(3)}`} style={{ height: `${Math.round((d.usd / max) * 100)}%` }} />
              ))}
            </div>
            <table className="plain">
              <tbody>{costs.by_task.map((t) => <tr key={t.task}><td>{t.task.replace(/_/g, " ")}</td><td>${t.usd.toFixed(3)}</td></tr>)}</tbody>
            </table>
            <p className="hint">When the daily budget is reached, ARIADNE stops model work until midnight in your timezone.
              Change the budget in Set up ARIADNE, step 7.</p>
          </>
        )}
      </section>
      <section className="card">
        <h2>Export your data</h2>
        <p>One zip with every record ARIADNE keeps for you (positions, emails, drafts, portals, costs) and all your files,
          decrypted. Your API key and tokens are not included.</p>
        <p><a className="button" href="/api/export">Download export</a></p>
      </section>
      <section className="card">
        <h2>Delete your account and all your data</h2>
        <p>This removes your account, every record, every stored file, your portal packs and the portal browser
          profile from this install. It cannot be undone. Export first if you want a copy. (Revoke ARIADNE in your
          Google account too, and delete your Telegram bot in BotFather if you no longer need it.)</p>
        <label>Your password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
        <label>Type DELETE to confirm<input value={confirmText} onChange={(e) => setConfirmText(e.target.value)} /></label>
        {error && <p role="alert" className="error">{error}</p>}
        <button className="danger" disabled={confirmText !== "DELETE" || !password} onClick={remove}>Delete everything</button>
      </section>
    </>
  );
}
