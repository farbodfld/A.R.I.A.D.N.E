"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError, type AuthStatus, type Me } from "@/lib/api";

export function Landing() {
  const router = useRouter();
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Me>("/api/me")
      .then(() => router.replace("/app"))
      .catch(async (e) => {
        if (e instanceof ApiError && e.status === 401) {
          try {
            setStatus(await api<AuthStatus>("/api/auth/status"));
          } catch (err) {
            setError(err instanceof ApiError ? err.message : "Cannot reach ARIADNE.");
          }
        } else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
      });
  }, [router]);

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!status) return <p>Loading...</p>;
  return (
    <div className="actions">
      <Link className="button" href="/login">Log in</Link>
      {status.signup_open && <Link className="button secondary" href="/signup">Create an account</Link>}
    </div>
  );
}
