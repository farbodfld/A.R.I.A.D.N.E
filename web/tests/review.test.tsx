import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

const draft = {
  id: 7, kind: "initial", status: "pending", to: "j.smith@leeds.ac.uk", subject: "PhD enquiry: robots",
  body: "Dear Dr Smith,\n\nHello.\n\nBest regards,\nAda", attachments: [{ document_id: 3, name: "CV.pdf", kind: "cv" }],
  notes: ["📌 Contact is optional."], issues: [], blocked: null, version: 1, position_id: 1, position_ids: [1],
  position_title: "Learning robots", university: "Leeds", score: 80, deadline: "2027-01-10", created_at: null,
};
const cats = { categories: [
  { kind: "reply", title: "Replies to supervisors", count: 0 },
  { kind: "initial", title: "New first emails", count: 1 },
  { kind: "reminder", title: "Reminders", count: 2 },
] };

describe("Review", () => {
  afterEach(() => vi.restoreAllMocks());

  it("opens the first category with drafts, shows every count, and approves after confirming", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      calls.push(`${init?.method || "GET"} ${url}`);
      if (url === "/api/drafts/overview") return new Response(JSON.stringify(cats));
      if (url === "/api/drafts?kind=initial") return new Response(JSON.stringify([draft]));
      if (url === "/api/drafts/7/approve") return new Response(JSON.stringify({ ...draft, status: "sent" }));
      return new Response("[]");
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { Review } = await import("@/components/Review");
    render(<Review />);
    expect(await screen.findByText("Learning robots")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "1. Replies to supervisors (0)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "3. Reminders (2)" })).toBeTruthy();
    expect(screen.getByText("CV.pdf").getAttribute("href")).toBe("/api/documents/3/file");
    fireEvent.click(screen.getByRole("button", { name: "✅ Approve and send" }));
    await waitFor(() => expect(calls).toContain("POST /api/drafts/7/approve"));
    expect(window.confirm).toHaveBeenCalledWith("Send this email to j.smith@leeds.ac.uk now? This cannot be undone.");
  });

  it("does not offer Approve for a blocked draft", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/drafts/overview") return new Response(JSON.stringify(cats));
      if (url.startsWith("/api/drafts?kind=")) return new Response(JSON.stringify([{ ...draft, blocked: "draft #7 was not sent: missing transcripts" }]));
      return new Response("[]");
    });
    const { Review } = await import("@/components/Review");
    render(<Review />);
    const btn = await screen.findByRole("button", { name: "✅ Approve and send" });
    expect((btn as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/missing transcripts/)).toBeTruthy();
  });
});
