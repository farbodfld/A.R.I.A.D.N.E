import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fromLines, fromPairs, fromWords, toPairs } from "@/lib/text";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams("step=gmail&gmail_error=You+cancelled+the+Google+sign+in."),
}));

describe("text helpers", () => {
  it("splits lines and words", () => {
    expect(fromLines(" a \n\n b\r\nc ")).toEqual(["a", "b", "c"]);
    expect(fromWords("coral, reefs\nocean ,")).toEqual(["coral", "reefs", "ocean"]);
  });
  it("round trips module marks, splitting at the last colon", () => {
    const mods = fromPairs("Statistics: Part 2: 72\nResearch Skills", "name", "mark");
    expect(mods).toEqual([{ name: "Statistics: Part 2", mark: "72" }, { name: "Research Skills", mark: "" }]);
    expect(toPairs(mods, "name", "mark")).toBe("Statistics: Part 2: 72\nResearch Skills");
  });
});

const state = {
  steps: [
    { key: "api_key", title: "Anthropic API key", done: true },
    { key: "documents", title: "Your documents", done: false },
    { key: "profile", title: "Your profile", done: false },
    { key: "interests", title: "Research interests", done: false },
    { key: "search_links", title: "Search links", done: false },
    { key: "gmail", title: "Connect Gmail", done: false },
    { key: "preferences", title: "How ARIADNE works for you", done: false },
  ],
  ready_to_finish: false, complete: false, next: "documents",
};

describe("Onboarding", () => {
  afterEach(() => vi.restoreAllMocks());
  it("opens the step from the URL and shows the Gmail error from the callback", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/onboarding") return new Response(JSON.stringify(state));
      if (url === "/api/gmail/status")
        return new Response(JSON.stringify({ client_set: true, connected: false, email: null,
          redirect_uri: "http://localhost:3000/api/gmail/callback" }));
      return new Response("{}", { status: 404 });
    });
    const { Onboarding } = await import("@/components/onboarding/Onboarding");
    render(<Onboarding />);
    expect(await screen.findByRole("heading", { name: "Connect Gmail" })).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("You cancelled the Google sign in."));
    expect(screen.getByText("http://localhost:3000/api/gmail/callback")).toBeTruthy();
    expect(screen.getAllByText("✓")).toHaveLength(1);
  });
});
