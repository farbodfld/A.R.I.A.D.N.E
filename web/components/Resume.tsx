"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type Halted } from "@/lib/api";

/** Shown when a step of today's work failed and the steps after it wait. */
export function Resume() {
  const [h, setH] = useState<Halted>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    api<Halted>("/api/runs/halted").then(setH).catch(() => undefined);
  }, []);
  async function go() {
    try {
      await api("/api/runs/resume", { method: "POST" });
      setH(null);
      setMsg("Going on with today's work. The results appear here as each step finishes.");
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "That did not work.");
    }
  }
  if (msg) return <p role="status" className="notice">{msg}</p>;
  if (!h) return null;
  return (
    <section className="card" role="alert">
      <h2>⛔ Today&apos;s work is paused</h2>
      <p>{h.failed_label} failed{h.error ? `: ${h.error}` : ""}.</p>
      <p>Waiting: {h.waiting_labels.join(", ")}. Fix the cause (for example the API key, the budget or Gmail), then:</p>
      <button onClick={go}>Resume</button>
    </section>
  );
}
