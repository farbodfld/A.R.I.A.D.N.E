import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MailItem } from "@/components/Inbox";

describe("MailItem", () => {
  it("shows the category, summary and position, and opens the body", () => {
    render(<MailItem m={{
      id: 1, direction: "in", sender: "j.smith@leeds.ac.uk", recipients: "me@x.com", subject: "Re: PhD enquiry",
      sent_at: "2026-12-01T10:00:00Z", category: "request_docs", summary: "She asks for transcripts.",
      position_id: 3, position_title: "Learning robots", thread_id: "t", body: "Could you send your transcripts?",
    }} />);
    expect(screen.getByText("Asks for documents")).toBeTruthy();
    expect(screen.getByText("She asks for transcripts.")).toBeTruthy();
    expect(screen.getByText("Position: Learning robots")).toBeTruthy();
    expect(screen.queryByText("Could you send your transcripts?")).toBeNull();
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByText("Could you send your transcripts?")).toBeTruthy();
  });
});
