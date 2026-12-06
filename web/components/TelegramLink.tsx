"use client";

import { useEffect, useState } from "react";
import { api, ApiError, type TelegramStatus } from "@/lib/api";

export function TelegramLink() {
  const [st, setSt] = useState<TelegramStatus | null>(null);
  const [link, setLink] = useState<{ code: string; url: string | null; bot_username: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = () => api<TelegramStatus>("/api/telegram").then(setSt).catch(() => undefined);
  useEffect(() => {
    load();
  }, []);
  if (!st) return null;
  if (!st.configured) {
    return (
      <p className="hint">
        No Telegram bot is set up on this install yet. Create one with BotFather and put its token in
        ARIADNE_TELEGRAM_BOT_TOKEN (README, Telegram), then restart ARIADNE.
      </p>
    );
  }
  async function makeCode() {
    setError(null);
    try {
      setLink(await api("/api/telegram/link", { method: "POST" }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  }
  async function unlink() {
    await api("/api/telegram/link", { method: "DELETE" }).catch(() => undefined);
    setLink(null);
    load();
  }
  return (
    <div className="telegram">
      {st.linked ? (
        <p className="notice">
          Telegram is linked{st.bot_username ? ` (@${st.bot_username})` : ""}.{" "}
          <button className="link" onClick={unlink}>Unlink</button>
        </p>
      ) : link ? (
        <p>
          {link.url ? <>Open <a href={link.url} target="_blank" rel="noreferrer">{link.url}</a> and press Start. </> : null}
          Or send <code>/start {link.code}</code> to {link.bot_username ? `@${link.bot_username}` : "your bot"}. The code works
          for 15 minutes. <button className="link" onClick={load}>I have done it</button>
        </p>
      ) : (
        <button className="secondary" onClick={makeCode}>Link Telegram</button>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
