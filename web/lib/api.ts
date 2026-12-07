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

/** Multipart upload (the browser sets the Content-Type boundary itself). */
export async function upload<T>(path: string, form: FormData, fetcher: typeof fetch = fetch): Promise<T> {
  let r: Response;
  try {
    r = await fetcher(path, { method: "POST", headers: { "X-Ariadne-Client": "web" }, body: form, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "Cannot reach ARIADNE. Is it running?");
  }
  const data = await r.json().catch(() => undefined);
  if (!r.ok) throw new ApiError(r.status, errorMessage(data?.detail, r.status));
  return data as T;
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

export type StepKey = "api_key" | "documents" | "profile" | "interests" | "search_links" | "gmail" | "preferences";
export type Onboarding = {
  steps: { key: StepKey; title: string; done: boolean }[];
  ready_to_finish: boolean;
  complete: boolean;
  next: StepKey | null;
};
export type Doc = {
  id: number; kind: string; label: string; filename: string; content_type: string;
  size_bytes: number; is_current: boolean; created_at?: string | null;
};
export type Module = { name: string; mark: string };
export type Thesis = { title: string; mark: string; supervisor: string; summary: string };
export type Education = {
  degree: string; institution: string; department: string; country: string; start: string; end: string;
  classification: string; overall_mark: string; modules: Module[]; thesis: Thesis | null;
};
export type Experience = { role: string; employer: string; location: string; start: string; end: string; points: string[] };
export type Project = { title: string; summary: string; link: string };
export type Language = { language: string; level: string };
export type EnglishTest = { name: string; overall: string; components: string; date: string };
export type Publication = { citation: string; status: string; link: string };
export type Referee = { title: string; name: string; position: string; institution: string; email: string; relationship: string };
export type ProfileData = {
  full_name: string; title: string; email: string; nationality: string;
  fee_status: "home" | "international" | "unknown";
  education: Education[]; experience: Experience[]; projects: Project[]; skills: string[];
  languages: Language[]; english_test: EnglishTest | null; publications: Publication[]; awards: string[];
  referees: Referee[]; do_not_mention: string[];
};
export type ProfileOut = {
  status: "empty" | "draft" | "confirmed"; data: ProfileData; missing_for_confirm: string[];
  extracted_at?: string | null; confirmed_at?: string | null; check_these: string[];
};
export type Preferences = {
  research_interests: string; keywords: string[]; exclude_topics: string[]; exclude_cities: string[];
  exclude_self_funded: boolean; exclude_home_fees_only: boolean; start_wanted: string;
};
export type SearchLink = {
  id: number; site: "findaphd" | "jobsac"; url: string; label: string; active: boolean;
  last_checked_at?: string | null; warnings: string[];
};
export type GmailStatus = { client_set: boolean; connected: boolean; email: string | null; redirect_uri: string };

export type Funding = "full_international" | "competition" | "unclear" | "home_only" | "partial" | "self_funded" | "unknown";
export type Position = {
  id: number; source: "findaphd" | "jobsac"; title: string; university: string | null; score: number | null;
  funding: Funding; deadline_text: string | null; deadline_date: string | null; apply_method: string | null;
  type: string | null; closed: boolean; link: string | null; created_at?: string | null;
};
export type PositionDetail = Position & {
  supervisor_contact: string | null; fit_note: string | null; fit_reason: string | null;
  application_route: string | null; status: string | null; email_done: boolean; portal_done: boolean;
};
export type PositionSummary = {
  open: number; closed: number; green: number; yellow: number; orange: number;
  deadline_within_14_days: number; excluded: number;
};
export type Excluded = { id: number; source: string; title: string; reason: string | null; link: string | null };
export type RunInfo = {
  id: number; kind: "jobsac" | "findaphd"; status: "queued" | "running" | "done" | "failed"; trigger: string;
  ok: boolean | null; created_at: string; started_at: string | null; finished_at: string | null;
  added: number | null; errors: string[]; error: string | null;
};
export type Note = { id: number; kind: string; text: string; created_at: string; read: boolean };

export type DraftKind = "reply" | "initial" | "reminder";
export type Category = { kind: DraftKind; title: string; count: number };
export type Attachment = { document_id: number; name: string; kind: string };
export type DraftItem = {
  id: number; kind: DraftKind; status: string; to: string; subject: string; body: string;
  attachments: Attachment[]; notes: string[]; issues: string[]; blocked: string | null; version: number;
  position_id: number | null; position_ids: number[]; position_title: string | null; university: string | null;
  score: number | null; deadline: string | null; created_at: string | null;
};
export type TelegramStatus = { configured: boolean; bot_username: string | null; linked: boolean; linked_at: string | null };
export type Task = { id: number; text: string; due_on: string | null; position_id: number | null };

export type Mail = {
  id: number; direction: "in" | "out"; sender: string; recipients: string | null; subject: string | null;
  sent_at: string; category: string | null; summary: string | null; position_id: number | null;
  position_title: string | null; thread_id: string; body: string;
};

export type PositionDocument = {
  id: number; kind: "statement" | "proposal" | "template"; label: string; filename: string; content_type: string;
  size_bytes: number; version: number | null; revisable: boolean; created_at: string | null;
};

export type PortalItem = {
  id: number; title: string; university: string | null; score: number | null; link: string | null;
  deadline: string | null; days_left: number | null; apply_method: string | null; invited: boolean;
  status: "packed" | "submitted" | "skipped" | null; packed_on: string | null; issues: string[];
  fill_status: "queued" | "opening" | "waiting_user" | "filling" | "ready_for_submit" | "stopped" | "failed" | null;
  fill_message: string | null; submitted_on: string | null; reference: string | null; how_to_start: string;
  cap: { name: string; max: number; submitted: number[]; full: boolean } | null;
};
export type PortalOverview = {
  mode: "browser" | "claude_session"; away: boolean; ready: PortalItem[]; choose: PortalItem[];
  submitted: PortalItem[]; portals_folder: string; view_url: string;
};
export type PortalKit = { folder: string; portals_folder: string; instructions: string; skill: string };

export type Halted = { failed: string | null; failed_label: string | null; error: string | null; waiting: string[]; waiting_labels: string[] } | null;
export type Costs = {
  today_usd: number; daily_budget_usd: number; last_days: number; total_usd: number; calls: number;
  by_day: { date: string; usd: number }[]; by_task: { task: string; usd: number }[];
};
export type ChatReply = { answer: string; drafts: { id: number; subject: string; to: string; status: string }[]; packs: number[] };
