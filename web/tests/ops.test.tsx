import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

describe("operations pages", () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  it("Resume shows what is paused and resumes it", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      calls.push(`${init?.method || "GET"} ${String(input)}`);
      if (String(input) === "/api/runs/halted") return new Response(JSON.stringify({
        failed: "outreach", failed_label: "Email drafting", error: "daily model budget of $3.00 reached",
        waiting: ["portals", "housekeeping"], waiting_labels: ["Portal packs", "Tidying up and the daily summary"] }));
      return new Response(JSON.stringify({ queued: ["outreach"] }));
    });
    const { Resume } = await import("@/components/Resume");
    render(<Resume />);
    expect(await screen.findByText(/Email drafting failed: daily model budget/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(calls).toContain("POST /api/runs/resume"));
    expect(await screen.findByText(/Going on with today's work/)).toBeTruthy();
  });

  it("the assistant sends a message and links the drafts it shows", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input) === "/api/chat/history") return new Response("[]");
      return new Response(JSON.stringify({ answer: "Draft #7 is ready.", packs: [301],
        drafts: [{ id: 7, subject: "PhD enquiry", to: "j@leeds.ac.uk", status: "pending" }] }));
    });
    const { Assistant } = await import("@/components/Assistant");
    render(<Assistant />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "draft an email for #3" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Draft #7 is ready.")).toBeTruthy();
    expect(screen.getByText("draft an email for #3")).toBeTruthy();
    expect(screen.getByText(/Draft #7: PhD enquiry/).getAttribute("href")).toBe("/app/review");
    expect(screen.getByText(/Portal pack ready: #301/)).toBeTruthy();
  });

  it("delete needs the password and DELETE", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      calls.push(`${init?.method || "GET"} ${String(input)} ${init?.body ?? ""}`);
      if (String(input) === "/api/costs") return new Response(JSON.stringify({ today_usd: 0.42, daily_budget_usd: 3,
        last_days: 30, total_usd: 5.1, calls: 80, by_day: [{ date: "2026-12-07", usd: 0.42 }],
        by_task: [{ task: "initial_email", usd: 2.5 }] }));
      return new Response(null, { status: 204 });
    });
    const { AccountSettings } = await import("@/components/AccountSettings");
    render(<AccountSettings />);
    expect(await screen.findByText("$0.42")).toBeTruthy();
    expect(screen.getByText("initial email")).toBeTruthy();
    const del = screen.getByRole("button", { name: "Delete everything" }) as HTMLButtonElement;
    expect(del.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Your password"), { target: { value: "correct horse" } });
    fireEvent.change(screen.getByLabelText("Type DELETE to confirm"), { target: { value: "DELETE" } });
    fireEvent.click(del);
    await waitFor(() => expect(calls).toContain('DELETE /api/me {"password":"correct horse"}'));
  });
});
