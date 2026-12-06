"use client";

import { useEffect, useState, type ReactNode } from "react";
import {
  api, type Education, type EnglishTest, type Experience, type ProfileData, type ProfileOut,
  type Project, type Publication, type Referee,
} from "@/lib/api";
import { fromLines, fromPairs, toLines, toPairs } from "@/lib/text";
import { Messages, useAction, type StepProps } from "./common";

const emptyEducation = (): Education => ({
  degree: "", institution: "", department: "", country: "", start: "", end: "",
  classification: "", overall_mark: "", modules: [], thesis: null,
});
const emptyExperience = (): Experience => ({ role: "", employer: "", location: "", start: "", end: "", points: [] });
const emptyProject = (): Project => ({ title: "", summary: "", link: "" });
const emptyPublication = (): Publication => ({ citation: "", status: "", link: "" });
const emptyReferee = (): Referee => ({ title: "", name: "", position: "", institution: "", email: "", relationship: "" });
const emptyThesis = () => ({ title: "", mark: "", supervisor: "", summary: "" });
const emptyTest = (): EnglishTest => ({ name: "", overall: "", components: "", date: "" });

function Text({ label, value, onChange, area }: { label: string; value: string; onChange: (v: string) => void; area?: boolean }) {
  return (
    <label>
      {label}
      {area ? <textarea rows={3} value={value} onChange={(e) => onChange(e.target.value)} />
        : <input value={value} onChange={(e) => onChange(e.target.value)} />}
    </label>
  );
}

/** A text box holding a list, kept as raw text while typing so new lines are not swallowed. */
function LinesBox({ label, value, onChange, hint, rows = 4 }: {
  label: string; value: string; onChange: (v: string) => void; hint?: string; rows?: number;
}) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <label>
      {label}
      <textarea rows={rows} value={text} onChange={(e) => setText(e.target.value)} onBlur={() => onChange(text)} />
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
}

function Entries<T>({ title, items, make, render, onChange }: {
  title: string; items: T[]; make: () => T; onChange: (xs: T[]) => void;
  render: (item: T, set: (patch: Partial<T>) => void) => ReactNode;
}) {
  return (
    <fieldset>
      <legend>{title}</legend>
      {items.map((it, i) => (
        <div className="entry" key={i}>
          {render(it, (patch) => onChange(items.map((x, j) => (j === i ? { ...x, ...patch } : x))))}
          <button className="link danger" onClick={() => onChange(items.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button className="secondary" onClick={() => onChange([...items, make()])}>Add</button>
    </fieldset>
  );
}

export function ProfileStep({ onChange }: StepProps) {
  const [out, setOut] = useState<ProfileOut | null>(null);
  const [d, setD] = useState<ProfileData | null>(null);
  const a = useAction();

  const load = async () => {
    const p = await api<ProfileOut>("/api/profile");
    setOut(p);
    setD(p.data);
  };
  useEffect(() => {
    load().catch(() => undefined);
  }, []);

  if (!out || !d) return <section className="card"><p>Loading...</p></section>;
  const set = (patch: Partial<ProfileData>) => setD({ ...d, ...patch });

  async function extract(replace: boolean) {
    const p = await a.run(() => api<ProfileOut>("/api/profile/extract", { method: "POST", body: { replace } }),
      "Your CV was read. Check every field below, correct anything wrong, then save and confirm.");
    if (p) {
      setOut(p);
      setD(p.data);
      onChange();
    }
  }
  async function save() {
    const p = await a.run(() => api<ProfileOut>("/api/profile", { method: "PUT", body: d }), "Saved.");
    if (p) {
      setOut({ ...p, check_these: out?.check_these ?? [] });
      onChange();
    }
    return p;
  }
  async function confirm() {
    if (!(await save())) return;
    const p = await a.run(() => api<ProfileOut>("/api/profile/confirm", { method: "POST" }),
      "Profile confirmed. ARIADNE will only state facts from it.");
    if (p) {
      setOut(p);
      onChange();
    }
  }

  return (
    <section className="card">
      <h2>Your profile</h2>
      <p>
        These are the only facts ARIADNE will ever state about you in emails, statements and portals. It reads them from
        your CV first; you correct and confirm them. Nothing is guessed: what is not in your CV stays empty until you fill it.
      </p>
      <p>Status: <strong>{out.status}</strong></p>
      <div className="row">
        {out.status !== "confirmed" ? (
          <button onClick={() => extract(false)} disabled={a.busy}>{a.busy ? "Reading your CV (up to a minute)..." : "Read my CV"}</button>
        ) : (
          <button className="secondary" disabled={a.busy}
            onClick={() => window.confirm("Read the CV again and replace your confirmed profile with a new draft?") && extract(true)}>
            Read my CV again
          </button>
        )}
      </div>
      <Messages error={a.error} notice={a.notice} />
      {out.check_these.length > 0 && (
        <div className="warn-box"><strong>Please check:</strong><ul>{out.check_these.map((x) => <li key={x}>{x}</li>)}</ul></div>
      )}

      <fieldset>
        <legend>About you</legend>
        <div className="grid2">
          <Text label="Full name" value={d.full_name} onChange={(v) => set({ full_name: v })} />
          <Text label="Title (e.g. Ms, Mr, Dr)" value={d.title} onChange={(v) => set({ title: v })} />
          <Text label="Email" value={d.email} onChange={(v) => set({ email: v })} />
          <Text label="Nationality" value={d.nationality} onChange={(v) => set({ nationality: v })} />
          <label>
            Fee status
            <select value={d.fee_status} onChange={(e) => set({ fee_status: e.target.value as ProfileData["fee_status"] })}>
              <option value="unknown">Choose...</option>
              <option value="home">Home (UK) fees</option>
              <option value="international">International fees</option>
            </select>
            <span className="hint">Decides which funded positions you are eligible for.</span>
          </label>
        </div>
      </fieldset>

      <Entries title="Education (most recent first)" items={d.education} make={emptyEducation}
        onChange={(education) => set({ education })}
        render={(e, s) => (
          <>
            <div className="grid2">
              <Text label="Degree" value={e.degree} onChange={(v) => s({ degree: v })} />
              <Text label="Institution" value={e.institution} onChange={(v) => s({ institution: v })} />
              <Text label="Department" value={e.department} onChange={(v) => s({ department: v })} />
              <Text label="Country" value={e.country} onChange={(v) => s({ country: v })} />
              <Text label="Start" value={e.start} onChange={(v) => s({ start: v })} />
              <Text label="End" value={e.end} onChange={(v) => s({ end: v })} />
              <Text label="Classification" value={e.classification} onChange={(v) => s({ classification: v })} />
              <Text label="Overall mark" value={e.overall_mark} onChange={(v) => s({ overall_mark: v })} />
            </div>
            <LinesBox label="Modules" hint="One per line, as 'Module name: mark'." value={toPairs(e.modules, "name", "mark")}
              onChange={(v) => s({ modules: fromPairs(v, "name", "mark") as Education["modules"] })} />
            {e.thesis ? (
              <div className="grid2">
                <Text label="Thesis title" value={e.thesis.title} onChange={(v) => s({ thesis: { ...e.thesis!, title: v } })} />
                <Text label="Thesis mark" value={e.thesis.mark} onChange={(v) => s({ thesis: { ...e.thesis!, mark: v } })} />
                <Text label="Thesis supervisor" value={e.thesis.supervisor} onChange={(v) => s({ thesis: { ...e.thesis!, supervisor: v } })} />
                <Text label="Thesis summary" area value={e.thesis.summary} onChange={(v) => s({ thesis: { ...e.thesis!, summary: v } })} />
              </div>
            ) : (
              <button className="link" onClick={() => s({ thesis: emptyThesis() })}>Add thesis or dissertation</button>
            )}
          </>
        )} />

      <Entries title="Experience (most recent first)" items={d.experience} make={emptyExperience}
        onChange={(experience) => set({ experience })}
        render={(e, s) => (
          <>
            <div className="grid2">
              <Text label="Role" value={e.role} onChange={(v) => s({ role: v })} />
              <Text label="Employer" value={e.employer} onChange={(v) => s({ employer: v })} />
              <Text label="Location" value={e.location} onChange={(v) => s({ location: v })} />
              <Text label="Start" value={e.start} onChange={(v) => s({ start: v })} />
              <Text label="End" value={e.end} onChange={(v) => s({ end: v })} />
            </div>
            <LinesBox label="What you did" hint="One point per line." value={toLines(e.points)} onChange={(v) => s({ points: fromLines(v) })} />
          </>
        )} />

      <Entries title="Projects" items={d.projects} make={emptyProject} onChange={(projects) => set({ projects })}
        render={(p, s) => (
          <>
            <Text label="Title" value={p.title} onChange={(v) => s({ title: v })} />
            <Text label="Summary" area value={p.summary} onChange={(v) => s({ summary: v })} />
            <Text label="Link" value={p.link} onChange={(v) => s({ link: v })} />
          </>
        )} />

      <Entries title="Publications" items={d.publications} make={emptyPublication} onChange={(publications) => set({ publications })}
        render={(p, s) => (
          <>
            <Text label="Citation" area value={p.citation} onChange={(v) => s({ citation: v })} />
            <div className="grid2">
              <Text label="Status (published, accepted, under review, preprint)" value={p.status} onChange={(v) => s({ status: v })} />
              <Text label="Link" value={p.link} onChange={(v) => s({ link: v })} />
            </div>
          </>
        )} />

      <fieldset>
        <legend>Skills, languages, awards</legend>
        <LinesBox label="Skills" hint="One per line." value={toLines(d.skills)} onChange={(v) => set({ skills: fromLines(v) })} />
        <LinesBox label="Languages" hint="One per line, as 'Language: level'." value={toPairs(d.languages, "language", "level")}
          onChange={(v) => set({ languages: fromPairs(v, "language", "level") as ProfileData["languages"] })} />
        <LinesBox label="Awards and scholarships" hint="One per line." value={toLines(d.awards)} onChange={(v) => set({ awards: fromLines(v) })} />
      </fieldset>

      <fieldset>
        <legend>English test</legend>
        {d.english_test ? (
          <div className="grid2">
            <Text label="Test (e.g. IELTS Academic)" value={d.english_test.name} onChange={(v) => set({ english_test: { ...d.english_test!, name: v } })} />
            <Text label="Overall" value={d.english_test.overall} onChange={(v) => set({ english_test: { ...d.english_test!, overall: v } })} />
            <Text label="Components" value={d.english_test.components} onChange={(v) => set({ english_test: { ...d.english_test!, components: v } })} />
            <Text label="Date" value={d.english_test.date} onChange={(v) => set({ english_test: { ...d.english_test!, date: v } })} />
            <button className="link danger" onClick={() => set({ english_test: null })}>Remove</button>
          </div>
        ) : (
          <button className="secondary" onClick={() => set({ english_test: emptyTest() })}>Add English test</button>
        )}
      </fieldset>

      <Entries title="Referees" items={d.referees} make={emptyReferee} onChange={(referees) => set({ referees })}
        render={(r, s) => (
          <div className="grid2">
            <Text label="Title" value={r.title} onChange={(v) => s({ title: v })} />
            <Text label="Name" value={r.name} onChange={(v) => s({ name: v })} />
            <Text label="Position" value={r.position} onChange={(v) => s({ position: v })} />
            <Text label="Institution" value={r.institution} onChange={(v) => s({ institution: v })} />
            <Text label="Email" value={r.email} onChange={(v) => s({ email: v })} />
            <Text label="Relationship (e.g. MSc supervisor)" value={r.relationship} onChange={(v) => s({ relationship: v })} />
          </div>
        )} />

      <fieldset>
        <legend>Never mention</legend>
        <LinesBox label="Things ARIADNE must never mention in applications" hint="One per line, e.g. a job you prefer to leave out."
          value={toLines(d.do_not_mention)} onChange={(v) => set({ do_not_mention: fromLines(v) })} rows={3} />
      </fieldset>

      {out.missing_for_confirm.length > 0 && (
        <p className="hint">Needed before confirming: {out.missing_for_confirm.join(", ")}.</p>
      )}
      <Messages error={a.error} notice={a.notice} />
      <div className="row">
        <button className="secondary" onClick={save} disabled={a.busy}>Save</button>
        <button onClick={confirm} disabled={a.busy}>Save and confirm</button>
      </div>
    </section>
  );
}
