"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, type Me, type Settings } from "@/lib/api";

const MODE_TEXT: Record<Settings["mode"], string> = {
  web: "Web: you review and approve everything here.",
  telegram: "Telegram: decisions come to your Telegram bot.",
  hybrid: "Hybrid: here while you are at the laptop, Telegram while you are away.",
};

export function Dashboard() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Me>("/api/me"), api<Settings>("/api/me/settings")])
      .then(([m, s]) => {
        setMe(m);
        setSettings(s);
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
        <p className="hint">
          Next: onboarding (your documents, profile, research interests and search links) arrives in Phase 2.
        </p>
      </section>
    </>
  );
}
