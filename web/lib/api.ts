/** Thin client for the ARIADNE API. Same origin (Next proxies /api), cookie based sessions. */

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type Detail = string | { msg?: string; loc?: (string | number)[] }[] | undefined;

export function errorMessage(detail: Detail, status: number): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((d) => {
        const field = d.loc?.[d.loc.length - 1];
        const msg = (d.msg || "Invalid value").replace(/^Value error, /, "");
        return field && typeof field === "string" ? `${field.replace(/_/g, " ")}: ${msg}` : msg;
      })
      .join(" ");
  }
  return status >= 500 ? "ARIADNE had a problem. Try again in a moment." : `Request failed (${status}).`;
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown } = {},
  fetcher: typeof fetch = fetch,
): Promise<T> {
  const method = init.method || "GET";
  const headers: Record<string, string> = { "X-Ariadne-Client": "web" };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetcher(path, {
      method,
      headers,
      credentials: "same-origin",
      cache: "no-store",
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach ARIADNE. Is it running?");
  }
  if (r.status === 204) return undefined as T;
  let data: { detail?: Detail } | undefined;
  try {
    data = await r.json();
  } catch {
    data = undefined;
  }
  if (!r.ok) throw new ApiError(r.status, errorMessage(data?.detail, r.status));
  return data as T;
}

export type Me = { id: number; email: string; display_name: string };
export type AuthStatus = { signup_open: boolean; profile: string; multi_user: boolean };
export type Settings = {
  mode: "web" | "telegram" | "hybrid";
  away: boolean;
  timezone: string;
  morning_run_time: string;
  inbox_check_times: string[];
  daily_email_limit: number;
  min_fit_score: number;
  reminder_spacing_days: number;
  max_reminders: number;
  daily_budget_usd: number;
  portal_fill_mode: "browser" | "claude_session";
};
