import { HealthBadge } from "@/components/HealthBadge";

export default function Home() {
  return (
    <main className="container">
      <h1>ARIADNE</h1>
      <p className="lead">Academic Research Intelligent Assistant for Doctoral Navigation &amp; Enrollment</p>
      <HealthBadge />
      <p>Sign up and onboarding arrive in the next phases.</p>
    </main>
  );
}
