"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Resume } from "@/components/Resume";
import Link from "next/link";
import { api, ApiError, type Category, type Me, type Note, type Onboarding, type PositionSummary, type Settings, type Task } from "@/lib/api";
import { TelegramLink } from "@/components/TelegramLink";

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
  const [cats, setCats] = useState<Category[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Me>("/api/me"), api<Settings>("/api/me/settings"), api<Onboarding>("/api/onboarding")])
      .then(([m, s, o]) => {
        setMe(m);
        setSettings(s);
        setOnboarding(o);
        api<PositionSummary>("/api/positions/summary").then(setSummary).catch(() => undefined);
        api<Note[]>("/api/notifications").then(setNotes).catch(() => undefined);
        api<{ categories: Category[] }>("/api/drafts/overview").then((x) => setCats(x.categories)).catch(() => undefined);
        api<Task[]>("/api/tasks").then(setTasks).catch(() => undefined);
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

  async function setAway(away: boolean) {
    const s = await api<Settings>("/api/me/settings", { method: "PATCH", body: { away } }).catch(() => null);
    if (s) setSettings(s);
  }
  async function taskDone(id: number) {
    await api(`/api/tasks/${id}/done`, { method: "POST" }).catch(() => undefined);
    setTasks(tasks.filter((t) => t.id !== id));
  }

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!me || !settings) return <p>Loading...</p>;
  return (
    <>
      <header className="topbar">
        <strong>ARIADNE</strong>
        <span>
          {me.display_name} ({me.email}) · <Link href="/app/assistant">Assistant</Link> ·{" "}
          <Link href="/app/settings">Account and costs</Link>{" "}
          <button className="link" onClick={logout}>
            Log out
          </button>
        </span>
      </header>
      <Resume />
      <section className="card">
        <h1>Welcome, {me.display_name}</h1>
        <p>Mode: {MODE_TEXT[settings.mode]}</p>
        {settings.mode === "hybrid" && (
          <p>
            {settings.away ? "🧳 Away: everything goes to Telegram. " : "💻 At the computer. "}
            <button className="secondary" onClick={() => setAway(!settings.away)}>
              {settings.away ? "I am back" : "I am going away"}
            </button>
          </p>
        )}
        {settings.mode !== "web" && <TelegramLink />}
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
        <h2>Emails to review</h2>
        <p>{cats.map((c) => `${c.title}: ${c.count}`).join(" · ") || "Loading..."}</p>
        <p><Link className="button" href="/app/review">Review emails</Link> <Link href="/app/inbox">PhD email</Link> <Link href="/app/portals">Portals</Link></p>
      </section>
      {tasks.length > 0 && (
        <section className="card">
          <h2>Your tasks ({tasks.length})</h2>
          <ul className="plain">
            {tasks.slice(0, 10).map((t) => (
              <li key={t.id}>{t.text}{t.due_on ? ` (by ${t.due_on})` : ""}{" "}
                <button className="link" onClick={() => taskDone(t.id)}>Done</button></li>
            ))}
          </ul>
        </section>
      )}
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
