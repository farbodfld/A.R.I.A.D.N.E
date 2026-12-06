import type { Funding } from "./api";

export function band(score: number | null): "green" | "yellow" | "orange" | "none" {
  if (score === null) return "none";
  if (score >= 70) return "green";
  if (score >= 50) return "yellow";
  return "orange";
}

export const FUNDING_LABEL: Record<Funding, string> = {
  full_international: "Fully funded (incl. international)",
  competition: "Competition funded",
  unclear: "Funding unclear",
  home_only: "Home students only",
  partial: "Home fees only",
  self_funded: "Self funded",
  unknown: "Not stated",
};

export const SITE: Record<string, string> = { findaphd: "FindAPhD", jobsac: "jobs.ac.uk" };

/** Days until a deadline (negative when passed), or null. `today` is injectable for tests. */
export function daysLeft(deadline: string | null, today: Date = new Date()): number | null {
  if (!deadline) return null;
  const d = new Date(deadline + "T00:00:00");
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((d.getTime() - t.getTime()) / 86_400_000);
}

/** "2026-11-17: text | 2026-11-16: older" -> newest first entries. */
export function statusHistory(status: string | null): { date: string; text: string }[] {
  if (!status) return [];
  return status.split(" | ").map((s) => {
    const m = /^(\d{4}-\d{2}-\d{2}): (.*)$/s.exec(s);
    return m ? { date: m[1], text: m[2] } : { date: "", text: s };
  });
}
