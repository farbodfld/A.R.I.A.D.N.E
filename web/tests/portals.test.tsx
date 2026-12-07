import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PortalCard } from "@/components/Portals";
import type { PortalItem } from "@/lib/api";

const base: PortalItem = {
  id: 301, title: "Learning robots", university: "Leeds", score: 80, link: null, deadline: "2027-01-10",
  days_left: 8, apply_method: "Portal", invited: false, status: "packed", packed_on: "2026-12-07", issues: [],
  fill_status: null, fill_message: null, submitted_on: null, reference: null, how_to_start: "", cap: null,
};

describe("PortalCard", () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  it("option B tells the user what to type", () => {
    render(<PortalCard p={base} mode="claude_session" away={false} viewUrl="" onChange={() => {}} />);
    expect(screen.getByText("portal 301")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Fill with ARIADNE" })).toBeNull();
  });

  it("option A starts the window, then offers Continue and Stop", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      calls.push(`${init?.method || "GET"} ${String(input)}`);
      return new Response("{}");
    });
    const { rerender } = render(<PortalCard p={base} mode="browser" away={false} viewUrl="http://localhost:6080" onChange={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Fill with ARIADNE" }));
    await waitFor(() => expect(calls).toContain("POST /api/portals/301/fill"));
    rerender(<PortalCard p={{ ...base, fill_status: "waiting_user", fill_message: "Log in, then press Continue." }}
      mode="browser" away={false} viewUrl="http://localhost:6080" onChange={() => {}} />);
    expect(screen.getByText("Log in, then press Continue.")).toBeTruthy();
    expect(screen.getByText("Open the portal window").getAttribute("href")).toBe("http://localhost:6080");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(calls).toContain("POST /api/portals/301/continue"));
  });

  it("records the submission with the reference after confirming", async () => {
    const bodies: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_i, init) => {
      bodies.push(String(init?.body));
      return new Response("{}");
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<PortalCard p={base} mode="browser" away={true} viewUrl="" onChange={() => {}} />);
    expect(screen.getByText(/You are away/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Reference"), { target: { value: "REF9" } });
    fireEvent.click(screen.getByRole("button", { name: "I submitted" }));
    await waitFor(() => expect(bodies).toContain(JSON.stringify({ reference: "REF9" })));
  });
});
