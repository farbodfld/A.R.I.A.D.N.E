"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Messages, useAction, type StepProps } from "./common";

type Status = { anthropic: { set: boolean; hint: string | null } };

export function ApiKeyStep({ onChange }: StepProps) {
  const [status, setStatus] = useState<Status | null>(null);
  const [key, setKey] = useState("");
  const a = useAction();

  useEffect(() => {
    api<Status>("/api/credentials").then(setStatus).catch(() => undefined);
  }, []);

  async function save() {
    const r = await a.run(() => api<{ hint: string }>("/api/credentials/anthropic", { method: "PUT", body: { api_key: key } }),
      "Key checked with Anthropic and saved (encrypted).");
    if (r) {
      setKey("");
      setStatus({ anthropic: { set: true, hint: r.hint } });
      onChange();
    }
  }

  return (
    <section className="card">
      <h2>Anthropic API key</h2>
      <p>
        ARIADNE uses Claude through your own API key, so model costs go to your Anthropic account. Create a key at{" "}
        <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noreferrer">console.anthropic.com</a>{" "}
        (add a payment method and some credit first). You set a daily spending limit in the last step.
      </p>
      {status?.anthropic.set && <p className="notice">A key is saved ({status.anthropic.hint}). Paste a new one to replace it.</p>}
      <label>
        API key
        <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder="sk-ant-..." autoComplete="off" />
      </label>
      <Messages error={a.error} notice={a.notice} />
      <button onClick={save} disabled={a.busy || !key.trim()}>{a.busy ? "Checking..." : "Check and save"}</button>
    </section>
  );
}
