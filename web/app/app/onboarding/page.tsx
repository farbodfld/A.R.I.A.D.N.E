import { Suspense } from "react";
import { Onboarding } from "@/components/onboarding/Onboarding";

export default function OnboardingPage() {
  return (
    <main className="container wide">
      <h1>Set up ARIADNE</h1>
      <Suspense fallback={<p>Loading...</p>}>
        <Onboarding />
      </Suspense>
    </main>
  );
}
