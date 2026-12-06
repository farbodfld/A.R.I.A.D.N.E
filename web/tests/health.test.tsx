import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { HealthBadge } from "@/components/HealthBadge";
import { describeHealth, fetchHealth, type Health } from "@/lib/health";

const ok: Health = { status: "ok", version: "0.1.0", profile: "local_single", database: true };

describe("describeHealth", () => {
  it("reports a running install", () => {
    expect(describeHealth(ok)).toEqual({ tone: "ok", text: "ARIADNE 0.1.0 is running (local single)." });
  });
  it("warns when the database is down", () => {
    expect(describeHealth({ ...ok, status: "degraded", database: false }).tone).toBe("warn");
  });
  it("errors when the API is unreachable", () => {
    expect(describeHealth(null).tone).toBe("error");
  });
});

describe("fetchHealth", () => {
  it("returns null on network failure", async () => {
    const failing = (() => Promise.reject(new Error("down"))) as unknown as typeof fetch;
    expect(await fetchHealth(failing)).toBeNull();
  });
  it("parses a good response", async () => {
    const good = (() => Promise.resolve(new Response(JSON.stringify(ok)))) as unknown as typeof fetch;
    expect(await fetchHealth(good)).toEqual(ok);
  });
});

describe("HealthBadge", () => {
  it("renders the status text", () => {
    render(<HealthBadge initial={ok} />);
    expect(screen.getByRole("status").textContent).toContain("is running");
  });
});
