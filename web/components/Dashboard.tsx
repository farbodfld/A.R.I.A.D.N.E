"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError, type Me, type Onboarding, type Settings } from "@/lib/api";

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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Me>("/api/me"), api<Settings>("/api/me/settings"), api<Onboarding>("/api/onboarding")])
      .then(([m, s, o]) => {
        setMe(m);
        setSettings(s);
        setOnboarding(o);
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
            Setup is complete. <Link href="/app/onboarding">Change your documents, profile or settings</Link>. The daily
            search arrives in the next phase.
          </p>
        )}
      </section>
    </>
  );
}
