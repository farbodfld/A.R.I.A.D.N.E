"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError, type Me, type Note, type Onboarding, type PositionSummary, type Settings } from "@/lib/api";

const MODE_TEXT: Record<Settings["mode"], string> = {
  web: "Web: you review and approve everything here.",
  telegram: "Telegram: decisions come to your Telegram bot.",
  hybrid: "Hybrid: here while you are at the laptop, Telegram while you are away.",
};

export function Dashboard() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [onboarding, setOnboarding] = useState<Onboarding | null>(null);
  const [summary, setSummary] = useState<PositionSummary | null>(null);
  const [notes, setNotes] = useState<Note[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Me>("/api/me"), api<Settings>("/api/me/settings"), api<Onboarding>("/api/onboarding")])
      .then(([m, s, o]) => {
        setMe(m);
        setSettings(s);
        setOnboarding(o);
        api<PositionSummary>("/api/positions/summary").then(setSummary).catch(() => undefined);
        api<Note[]>("/api/notifications").then(setNotes).catch(() => undefined);
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) router.replace("/login");
        else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
      });
  }, [router]);

  async function logout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace("/");
  }

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!me || !settings) return <p>Loading...</p>;
  return (
    <>
      <header className="topbar">
        <strong>ARIADNE</strong>
        <span>
          {me.display_name} ({me.email}){" "}
          <button className="link" onClick={logout}>
            Log out
          </button>
        </span>
      </header>
      <section className="card">
        <h1>Welcome, {me.display_name}</h1>
        <p>Mode: {MODE_TEXT[settings.mode]}</p>
        {onboarding && !onboarding.complete ? (
          <>
            <p>
              Setup: {onboarding.steps.filter((x) => x.done).length} of {onboarding.steps.length} steps done.
            </p>
            <p><Link className="button" href="/app/onboarding">Continue setup</Link></p>
          </>
        ) : (
          <p>
            Setup is complete. <Link href="/app/onboarding">Change your documents, profile or settings</Link>.
          </p>
        )}
      </section>
      <section className="card">
        <h2>Positions</h2>
        {summary ? (
          <p>
            {summary.open} open: {summary.green} strong, {summary.yellow} good, {summary.orange} possible.{" "}
            {summary.deadline_within_14_days} closing within 14 days.
          </p>
        ) : <p className="hint">Loading...</p>}
        <p><Link className="button" href="/app/positions">See positions</Link></p>
      </section>
      {notes.length > 0 && (
        <section className="card">
          <h2>Latest from ARIADNE</h2>
          {notes.slice(0, 5).map((n) => (
            <div key={n.id} className={`note ${n.read ? "" : "unread"}`}>
              <span className="hint">{new Date(n.created_at).toLocaleString()}</span>
              <pre>{n.text}</pre>
            </div>
          ))}
          <button className="link" onClick={() => api("/api/notifications/read", { method: "POST" }).then(() =>
            setNotes(notes.map((n) => ({ ...n, read: true }))))}>Mark all as read</button>
        </section>
      )}
    </>
  );
}
