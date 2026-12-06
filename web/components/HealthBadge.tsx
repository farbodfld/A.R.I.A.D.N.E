"use client";

import { useEffect, useState } from "react";
import { describeHealth, fetchHealth, type Health } from "@/lib/health";

export function HealthBadge({ initial }: { initial?: Health | null }) {
  const [health, setHealth] = useState<Health | null | undefined>(initial);

  useEffect(() => {
    if (initial === undefined) fetchHealth().then(setHealth);
  }, [initial]);

  if (health === undefined) return <p role="status">Checking ARIADNE...</p>;
  const view = describeHealth(health);
  return (
    <p role="status" className={`badge badge-${view.tone}`}>
      {view.text}
    </p>
  );
}
