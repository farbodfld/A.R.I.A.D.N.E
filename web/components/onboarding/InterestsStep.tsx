"use client";

import { useEffect, useState } from "react";
import { api, type Preferences } from "@/lib/api";
import { fromWords } from "@/lib/text";
import { Messages, useAction, type StepProps } from "./common";

export function InterestsStep({ onChange }: StepProps) {
  const [p, setP] = useState<Preferences | null>(null);
  const [kw, setKw] = useState("");
  const [topics, setTopics] = useState("");
  const [cities, setCities] = useState("");
  const a = useAction();

  useEffect(() => {
    api<Preferences>("/api/search/preferences").then((x) => {
      setP(x);
      setKw(x.keywords.join(", "));
      setTopics(x.exclude_topics.join(", "));
      setCities(x.exclude_cities.join(", "));
    }).catch(() => undefined);
  }, []);
  if (!p) return <section className="card"><p>Loading...</p></section>;

  async function save() {
    const body = { ...p, keywords: fromWords(kw), exclude_topics: fromWords(topics), exclude_cities: fromWords(cities) };
    const r = await a.run(() => api<Preferences>("/api/search/preferences", { method: "PUT", body }), "Saved.");
    if (r) {
      setP(r);
      onChange();
    }
  }

  return (
    <section className="card">
      <h2>Research interests</h2>
      <p>ARIADNE scores every advert against these and your profile, and skips what you will not consider.</p>
      <label>
        What you want to research
        <textarea rows={4} value={p.research_interests} onChange={(e) => setP({ ...p, research_interests: e.target.value })}
          placeholder="A few sentences: topics, methods, applications you care about." />
      </label>
      <label>
        Keywords
        <input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="e.g. coral reefs, ocean acidification, remote sensing" />
        <span className="hint">Comma separated. Also used to suggest search links.</span>
      </label>
      <label>
        Topics you will not consider
        <input value={topics} onChange={(e) => setTopics(e.target.value)} placeholder="comma separated" />
      </label>
      <label>
        Cities you will not consider
        <input value={cities} onChange={(e) => setCities(e.target.value)} placeholder="comma separated" />
      </label>
      <label className="check">
        <input type="checkbox" checked={p.exclude_self_funded} onChange={(e) => setP({ ...p, exclude_self_funded: e.target.checked })} />
        Skip self funded positions
      </label>
      <label className="check">
        <input type="checkbox" checked={p.exclude_home_fees_only} onChange={(e) => setP({ ...p, exclude_home_fees_only: e.target.checked })} />
        Skip positions funded for home (UK) students only
      </label>
      <label>
        When you want to start
        <input value={p.start_wanted} onChange={(e) => setP({ ...p, start_wanted: e.target.value })} placeholder="e.g. October 2027" />
      </label>
      <Messages error={a.error} notice={a.notice} />
      <div className="row">
        <button onClick={save} disabled={a.busy}>Save</button>
        <button className="secondary" disabled={a.busy} onClick={() => a.run(
          () => api<{ forgotten: number }>("/api/discovery/rescreen-skipped", { method: "POST" }),
          "Adverts skipped as off topic or low fit will be screened again in the next search.")}>
          Screen skipped adverts again
        </button>
      </div>
      <p className="hint">Changed your interests? Screen skipped adverts again so the next search looks at them with the new interests.</p>
    </section>
  );
}
