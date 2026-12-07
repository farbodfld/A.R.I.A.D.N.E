"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Mail } from "@/lib/api";

export const CATEGORY: Record<string, string> = {
  positive: "Positive", rejection: "Rejection", question: "Question", request_docs: "Asks for documents",
  admin: "Admin", other: "Other", auto_reply: "Auto reply",
};

export function MailItem({ m }: { m: Mail }) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`mail ${m.direction}`}>
      <button className="mail-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="hint">{new Date(m.sent_at).toLocaleDateString()}</span>
        <span>{m.direction === "in" ? `From ${m.sender}` : `To ${m.recipients}`}</span>
        {m.category && <span className={`tag cat-${m.category}`}>{CATEGORY[m.category] ?? m.category}</span>}
        <strong>{m.subject}</strong>
      </button>
      {m.summary && <p className="hint">{m.summary}</p>}
      {m.position_title && <p className="hint">Position: {m.position_title}</p>}
      {open && <pre className="email">{m.body}</pre>}
    </li>
  );
}

export function Inbox() {
  const router = useRouter();
  const [mails, setMails] = useState<Mail[]>([]);
  const [since, setSince] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Mail[]>("/api/emails").then(setMails).catch((e) => {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
    });
  }, [router]);
  useEffect(() => {
    load();
  }, [load]);

  async function run(path: string, body: unknown, ok: string) {
    setError(null);
    try {
      await api(path, { method: "POST", body });
      setNotice(ok);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }

  return (
    <>
      <header className="topbar">
        <strong>PhD email</strong>
        <span><Link href="/app/review">Review emails</Link> · <Link href="/app">Dashboard</Link></span>
      </header>
      <p className="hint">
        Emails with supervisors and admissions offices, as ARIADNE understood them. Your inbox is checked at your
        inbox times; replies that need an answer get a draft in Review emails.
      </p>
      {error && <p role="alert" className="error">{error}</p>}
      {notice && <p role="status" className="notice">{notice}</p>}
      <div className="row">
        <button onClick={() => run("/api/inbox/check", undefined, "Checking your inbox now. New emails appear here in a minute or two.")}>
          Check inbox now
        </button>
        <label>
          Import past email from
          <input type="date" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        <button className="secondary" disabled={!since}
          onClick={() => run("/api/inbox/backfill", { since }, "Importing past PhD email. No replies are drafted for it.")}>
          Import
        </button>
      </div>
      {mails.length === 0 ? (
        <p className="hint">No PhD email recorded yet.</p>
      ) : (
        <ul className="plain mails">{mails.map((m) => <MailItem key={m.id} m={m} />)}</ul>
      )}
    </>
  );
}
