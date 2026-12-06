import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { api, ApiError, errorMessage } from "@/lib/api";
import { validateSignup } from "@/lib/validate";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

describe("validateSignup", () => {
  const ok = { name: "Ada", email: "ada@example.org", password: "long enough pw", confirm: "long enough pw" };
  it("accepts a good form", () => expect(validateSignup(ok)).toBeNull());
  it("needs a name", () => expect(validateSignup({ ...ok, name: " " })).toMatch(/name/));
  it("needs a valid email", () => expect(validateSignup({ ...ok, email: "ada" })).toMatch(/email/));
  it("needs a long password", () =>
    expect(validateSignup({ ...ok, password: "short", confirm: "short" })).toMatch(/10 characters/));
  it("needs matching passwords", () => expect(validateSignup({ ...ok, confirm: "other one!!" })).toMatch(/match/));
});

describe("errorMessage", () => {
  it("uses a string detail", () => expect(errorMessage("Wrong email or password.", 401)).toBe("Wrong email or password."));
  it("flattens validation errors", () =>
    expect(errorMessage([{ loc: ["body", "max_reminders"], msg: "Input should be less than or equal to 4" }], 422)).toBe(
      "max reminders: Input should be less than or equal to 4",
    ));
  it("strips the 'Value error' prefix", () =>
    expect(errorMessage([{ loc: ["body", "timezone"], msg: "Value error, unknown timezone" }], 422)).toBe(
      "timezone: unknown timezone",
    ));
  it("hides server errors", () => expect(errorMessage(undefined, 500)).toMatch(/problem/));
});

describe("api", () => {
  it("sends the client header and JSON body", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: 1 }), { status: 201 }));
    await api("/api/auth/signup", { method: "POST", body: { a: 1 } }, fetcher);
    const [, init] = fetcher.mock.calls[0];
    expect(init.headers["X-Ariadne-Client"]).toBe("web");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
    expect(init.credentials).toBe("same-origin");
  });
  it("throws ApiError with the API's message", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Not signed in." }), { status: 401 }));
    await expect(api("/api/me", {}, fetcher)).rejects.toEqual(new ApiError(401, "Not signed in."));
  });
  it("handles 204", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    await expect(api("/api/auth/logout", { method: "POST" }, fetcher)).resolves.toBeUndefined();
  });
  it("reports an unreachable API", async () => {
    const fetcher = vi.fn().mockRejectedValue(new Error("down"));
    await expect(api("/api/me", {}, fetcher)).rejects.toMatchObject({ status: 0 });
  });
});

describe("AuthForm", () => {
  it("shows a client side error before calling the API", async () => {
    const { AuthForm } = await import("@/components/AuthForm");
    const spy = vi.spyOn(globalThis, "fetch");
    render(<AuthForm kind="signup" />);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Enter your name.");
    expect(spy).not.toHaveBeenCalled();
  });
});
