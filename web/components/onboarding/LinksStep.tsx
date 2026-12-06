"use client";

import { useEffect, useState } from "react";
import { api, type SearchLink } from "@/lib/api";
import { Messages, useAction, type StepProps } from "./common";

type Suggestion = { site: string; url: string; note: string };
const SITE_NAME: Record<string, string> = { findaphd: "FindAPhD", jobsac: "jobs.ac.uk" };

export function LinksStep({ onChange }: StepProps) {
  const [links, setLinks] = useState<SearchLink[]>([]);
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const a = useAction();

  const load = () => api<SearchLink[]>("/api/search/links").then(setLinks).catch(() => undefined);
  useEffect(() => {
    load();
  }, []);

  async function add() {
    const r = await a.run(() => api<SearchLink>("/api/search/links", { method: "POST", body: { url, label } }), "Link added.");
    if (r) {
      setWarnings(r.warnings);
      setUrl("");
      setLabel("");
      await load();
      onChange();
    }
  }
  async function suggest() {
    const r = await a.run(() => api<{ suggestions: Suggestion[] }>("/api/search/links/suggest", { method: "POST", body: {} }));
    if (r) {
      setSuggestions(r.suggestions);
      if (!r.suggestions.length) a.setError("Add keywords in the Research interests step first.");
    }
  }
  async function toggle(l: SearchLink) {
    await a.run(() => api(`/api/search/links/${l.id}`, { method: "PATCH", body: { active: !l.active } }));
    await load();
    onChange();
  }
  async function remove(l: SearchLink) {
    await a.run(() => api(`/api/search/links/${l.id}`, { method: "DELETE" }));
    await load();
    onChange();
  }

  return (
    <section className="card">
      <h2>Search links</h2>
      <p>ARIADNE checks your own search pages on FindAPhD and jobs.ac.uk every day. To build one:</p>
      <ol>
        <li>Open <a href="https://www.findaphd.com" target="_blank" rel="noreferrer">findaphd.com</a> or{" "}
          <a href="https://www.jobs.ac.uk" target="_blank" rel="noreferrer">jobs.ac.uk</a> and search for your field.</li>
        <li>Apply the filters you want: a UK location, your subject area, and funding (on FindAPhD, &quot;non-EU students&quot;
          if you need international fees covered; on jobs.ac.uk, job type &quot;PhDs&quot;).</li>
        <li>Copy the address of the results page from the browser&apos;s address bar and paste it below.</li>
      </ol>
      <p className="hint">Add one link per subject area if your interests span several. Up to 10 links.</p>
      <button className="secondary" onClick={suggest} disabled={a.busy}>Suggest links from my keywords</button>
      {suggestions.length > 0 && (
        <ul className="plain">
          {suggestions.map((s) => (
            <li key={s.url}>
              <strong>{SITE_NAME[s.site]}:</strong> <a href={s.url} target="_blank" rel="noreferrer">open the suggested search</a>.{" "}
              <span className="hint">{s.note}</span>{" "}
              <button className="link" onClick={() => setUrl(s.url)}>Use as is</button>
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <label className="grow">
          Search results address
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.findaphd.com/phds/united-kingdom/..." />
        </label>
        <label>
          Name (optional)
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Marine biology" />
        </label>
      </div>
      <Messages error={a.error} notice={a.notice} />
      {warnings.length > 0 && <div className="warn-box"><ul>{warnings.map((w) => <li key={w}>{w}</li>)}</ul></div>}
      <button onClick={add} disabled={a.busy || !url.trim()}>Add link</button>

      {links.length > 0 && (
        <table className="list">
          <thead><tr><th>Site</th><th>Link</th><th>Checked daily</th><th /></tr></thead>
          <tbody>
            {links.map((l) => (
              <tr key={l.id}>
                <td>{SITE_NAME[l.site]}</td>
                <td className="url"><a href={l.url} target="_blank" rel="noreferrer">{l.label || l.url}</a></td>
                <td><input type="checkbox" checked={l.active} onChange={() => toggle(l)} aria-label="Checked daily" /></td>
                <td><button className="link danger" onClick={() => remove(l)}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
