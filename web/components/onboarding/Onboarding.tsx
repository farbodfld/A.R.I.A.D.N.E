"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Onboarding as State, type StepKey } from "@/lib/api";
import { ApiKeyStep } from "./ApiKeyStep";
import { DocumentsStep } from "./DocumentsStep";
import { GmailStep } from "./GmailStep";
import { InterestsStep } from "./InterestsStep";
import { LinksStep } from "./LinksStep";
import { PreferencesStep } from "./PreferencesStep";
import { ProfileStep } from "./ProfileStep";

export function Onboarding() {
  const router = useRouter();
  const params = useSearchParams();
  const [state, setState] = useState<State | null>(null);
  const [step, setStep] = useState<StepKey | null>((params.get("step") as StepKey) || null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const s = await api<State>("/api/onboarding");
      setState(s);
      setStep((cur) => cur ?? s.next ?? "api_key");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) router.replace("/login");
      else setError(e instanceof ApiError ? e.message : "Cannot reach ARIADNE.");
    }
  }, [router]);
  useEffect(() => {
    refresh();
  }, [refresh]);

  if (error) return <p role="alert" className="error">{error}</p>;
  if (!state || !step) return <p>Loading...</p>;
  const props = { onChange: refresh };
  const index = state.steps.findIndex((s) => s.key === step);
  const next = state.steps[index + 1];

  return (
    <div className="wizard">
      <nav aria-label="Onboarding steps">
        <ol>
          {state.steps.map((s) => (
            <li key={s.key}>
              <button className={`step ${s.key === step ? "current" : ""}`} onClick={() => setStep(s.key)}>
                <span className={`dot ${s.done ? "done" : ""}`}>{s.done ? "✓" : ""}</span>{s.title}
              </button>
            </li>
          ))}
        </ol>
        <Link href="/app">Back to dashboard</Link>
      </nav>
      <div>
        {state.complete && <p className="notice">Onboarding is complete. You can come back here to change anything.</p>}
        {step === "api_key" && <ApiKeyStep {...props} />}
        {step === "documents" && <DocumentsStep {...props} />}
        {step === "profile" && <ProfileStep {...props} />}
        {step === "interests" && <InterestsStep {...props} />}
        {step === "search_links" && <LinksStep {...props} />}
        {step === "gmail" && (
          <GmailStep {...props} result={{ ok: params.get("gmail") === "connected", error: params.get("gmail_error") || undefined }} />
        )}
        {step === "preferences" && <PreferencesStep {...props} ready={state.ready_to_finish} />}
        {next && <p><button className="link" onClick={() => setStep(next.key)}>Next: {next.title}</button></p>}
      </div>
    </div>
  );
}
