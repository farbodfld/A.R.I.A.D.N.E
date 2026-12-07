"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type ChatReply } from "@/lib/api";

type Turn = { role: "user" | "assistant"; content: string; reply?: ChatReply };

export function Assistant() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api<Turn[]>("/api/chat/history").then((h) => setTurns((t) => (t.length ? t : h))).catch(() => undefined);
  }, []);
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [turns]);

  async function send() {
    const message = text.trim();
    if (!message) return;
    setBusy(true);
    setError(null);
    setTurns((t) => [...t, { role: "user", content: message }]);
    setText("");
    try {
      const r = await api<ChatReply>("/api/chat", { method: "POST", body: { message } });
      setTurns((t) => [...t, { role: "assistant", content: r.answer, reply: r }]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  }

  async function reset() {
    await api("/api/chat/reset", { method: "POST" }).catch(() => undefined);
    setTurns([]);
  }

  return (
    <>
      <header className="topbar">
        <strong>Assistant</strong>
        <span><button className="link" onClick={reset}>New conversation</button> · <Link href="/app">Dashboard</Link></span>
      </header>
      <p className="hint">
        Ask about your positions, emails, deadlines and costs, or ask it to prepare things (a first email, a statement,
        a portal pack). It never sends anything: drafts wait for your Approve on Review emails.
      </p>
      <div className="chat">
        {turns.map((t, i) => (
          <div key={i} className={`bubble ${t.role}`}>
            <p>{t.content}</p>
            {t.reply?.drafts.map((d) => (
              <p key={d.id} className="hint">
                <Link href="/app/review">Draft #{d.id}: {d.subject}</Link> (to {d.to}, {d.status})
              </p>
            ))}
            {t.reply && t.reply.packs.length > 0 && (
              <p className="hint"><Link href="/app/portals">Portal pack ready: {t.reply.packs.map((p) => `#${p}`).join(", ")}</Link></p>
            )}
          </div>
        ))}
        {busy && <div className="bubble assistant"><p className="hint">Thinking...</p></div>}
        <div ref={end} />
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="row">
        <textarea rows={3} value={text} aria-label="Message" placeholder="e.g. Which deadlines are this week?"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button onClick={send} disabled={busy || !text.trim()}>Send</button>
      </div>
    </>
  );
}
