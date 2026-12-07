import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PositionDocuments } from "@/components/PositionDocuments";

const rows = [
  { id: 11, kind: "statement", label: "Personal statement v2", filename: "Ada_Personal_Statement_v2.pdf",
    content_type: "application/pdf", size_bytes: 900, version: 2, revisable: true, created_at: null },
  { id: 10, kind: "statement", label: "Personal statement v2", filename: "Ada_Personal_Statement_v2.docx",
    content_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", size_bytes: 900,
    version: 2, revisable: false, created_at: null },
];

describe("PositionDocuments", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists versions, queues writing and revises a PDF version", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      calls.push(`${init?.method || "GET"} ${url} ${init?.body && typeof init.body === "string" ? init.body : ""}`);
      if (url === "/api/positions/5/documents") return new Response(JSON.stringify(rows));
      if (url.endsWith("/revise")) return new Response(JSON.stringify({ ...rows[0], id: 12, label: "Personal statement v3" }));
      return new Response(JSON.stringify({ run: { id: 1 } }));
    });
    render(<PositionDocuments pid={5} />);
    expect((await screen.findByText("Ada_Personal_Statement_v2.pdf")).getAttribute("href")).toBe("/api/documents/11/file");
    expect(screen.getAllByRole("button", { name: "Ask for changes" })).toHaveLength(1);    // only the PDF
    fireEvent.click(screen.getByRole("button", { name: "Write a proposal" }));
    await waitFor(() => expect(calls.some((c) => c.startsWith("POST /api/positions/5/documents/write {\"kind\":\"proposal\"}"))).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Ask for changes" }));
    fireEvent.change(screen.getByPlaceholderText(/What to change/), { target: { value: "shorter please" } });
    fireEvent.click(screen.getByRole("button", { name: "Make a new version" }));
    expect(await screen.findByText(/Personal statement v3 is ready/)).toBeTruthy();
    expect(calls.some((c) => c.startsWith("POST /api/positions/5/documents/11/revise {\"instruction\":\"shorter please\"}"))).toBe(true);
  });
});
