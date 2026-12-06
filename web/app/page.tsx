import { HealthBadge } from "@/components/HealthBadge";
import { Landing } from "@/components/Landing";

export default function Home() {
  return (
    <main className="container">
      <h1>ARIADNE</h1>
      <p className="lead">Academic Research Intelligent Assistant for Doctoral Navigation &amp; Enrollment</p>
      <p>Your thread through the PhD labyrinth: funded UK PhD positions found, scored, emailed and followed up, with nothing sent without your approval.</p>
      <Landing />
      <footer>
        <HealthBadge />
      </footer>
    </main>
  );
}
