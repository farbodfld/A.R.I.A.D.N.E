"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, ApiError, type Me } from "@/lib/api";
import { MIN_PASSWORD, validateSignup } from "@/lib/validate";

export function AuthForm({ kind }: { kind: "login" | "signup" }) {
  const router = useRouter();
  const [f, setF] = useState({ name: "", email: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    const problem = kind === "signup" ? validateSignup(f) : null;
    if (problem) return setError(problem);
    setBusy(true);
    setError(null);
    try {
      if (kind === "signup") {
        await api<Me>("/api/auth/signup", {
          method: "POST",
          body: { display_name: f.name, email: f.email, password: f.password },
        });
      } else {
        await api<Me>("/api/auth/login", { method: "POST", body: { email: f.email, password: f.password } });
      }
      router.push("/app");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="card" noValidate>
      <h1>{kind === "signup" ? "Create your ARIADNE account" : "Log in to ARIADNE"}</h1>
      {kind === "signup" && (
        <label>
          Name
          <input value={f.name} onChange={set("name")} autoComplete="name" required />
        </label>
      )}
      <label>
        Email
        <input type="email" value={f.email} onChange={set("email")} autoComplete="email" required />
      </label>
      <label>
        Password
        <input
          type="password"
          value={f.password}
          onChange={set("password")}
          autoComplete={kind === "signup" ? "new-password" : "current-password"}
          required
        />
      </label>
      {kind === "signup" && (
        <>
          <label>
            Confirm password
            <input type="password" value={f.confirm} onChange={set("confirm")} autoComplete="new-password" required />
          </label>
          <p className="hint">At least {MIN_PASSWORD} characters.</p>
        </>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy}>
        {busy ? "Please wait..." : kind === "signup" ? "Create account" : "Log in"}
      </button>
      <p className="hint">
        {kind === "signup" ? (
          <>
            Already have an account? <Link href="/login">Log in</Link>
          </>
        ) : (
          <>
            New here? <Link href="/signup">Create an account</Link>
          </>
        )}
      </p>
    </form>
  );
}
