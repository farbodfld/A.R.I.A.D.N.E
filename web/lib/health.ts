export type Health = {
  status: "ok" | "degraded";
  version: string;
  profile: "local_single" | "local_multi" | "server";
  database: boolean;
};

export type HealthView = { tone: "ok" | "warn" | "error"; text: string };

export function describeHealth(h: Health | null): HealthView {
  if (!h) return { tone: "error", text: "The ARIADNE API is not reachable. Is the api container running?" };
  if (!h.database) return { tone: "warn", text: `API ${h.version} is up, but the database is not reachable.` };
  return { tone: "ok", text: `ARIADNE ${h.version} is running (${h.profile.replace("_", " ")}).` };
}

export async function fetchHealth(fetcher: typeof fetch = fetch): Promise<Health | null> {
  try {
    const r = await fetcher("/api/health", { cache: "no-store" });
    return r.ok ? ((await r.json()) as Health) : null;
  } catch {
    return null;
  }
}
