"use client";

import { ArrowRight, Check, Copy, Link2, LockKeyhole, Plus, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Loading, Notice, Status } from "@/components/shell";
import { ApiError, errorMessage, isFinished, requestApi, type Invite, type Session } from "@/lib/api";

export function Workspace() {
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [mode, setMode] = useState<"loading" | "locked" | "open" | "error">("loading");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load(signal?: AbortSignal) {
    try {
      setSessions(await requestApi<Session[]>("/recruiter/interviews", { signal }));
      setMode("open");
    } catch (error) {
      if (signal?.aborted) return;
      if (error instanceof ApiError && error.status === 401) setMode("locked");
      else {
        setError(errorMessage(error, "Could not load the workspace. Try again."));
        setMode("error");
      }
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve().then(() => {
      if (!controller.signal.aborted) void load(controller.signal);
    });
    return () => controller.abort();
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const password = new FormData(event.currentTarget).get("password");
    try {
      await requestApi("/recruiter/login", { method: "POST", body: { password } });
      await load();
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await requestApi("/recruiter/logout", { method: "POST" });
      setSessions(null);
      setMode("locked");
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  if (mode === "loading") return <Loading>Loading workspace…</Loading>;
  if (mode === "error") return <section className="card compact-card"><Notice warning>{error}</Notice><button className="button button-secondary" onClick={() => void load()}>Try again</button></section>;
  if (mode === "locked") return (
    <section className="card auth-card" aria-labelledby="workspace-sign-in">
      <div className="feature-icon"><LockKeyhole size={21} aria-hidden /></div>
      <div><h1 id="workspace-sign-in">Recruiter workspace</h1><p className="muted">Sign in to set up interviews and review transcripts.</p></div>
      <form onSubmit={signIn} className="form-stack">
        <label className="field">Workspace password<input type="password" name="password" autoComplete="current-password" required maxLength={1024} /></label>
        {error && <Notice warning>{error}</Notice>}
        <button className="button button-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}<ArrowRight size={17} aria-hidden /></button>
      </form>
    </section>
  );

  return (
    <>
      <div className="page-title title-row">
        <h1>Recruiter workspace</h1>
        <button className="button button-secondary" onClick={signOut} disabled={busy}>Sign out</button>
      </div>
      {error && <Notice warning>{error}</Notice>}
      <div className="workspace-grid">
        <InterviewForm refresh={() => void load()} />
        <SessionList sessions={sessions ?? []} refresh={() => void load()} />
      </div>
    </>
  );
}

function InterviewForm({ refresh }: { refresh: () => void }) {
  const [questions, setQuestions] = useState<string[]>(["first-question", "second-question"]);
  const [competencies, setCompetencies] = useState<string[]>(["first-competency"]);
  const [invite, setInvite] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const linkField = useRef<HTMLInputElement>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    setCopied(false);
    try {
      const result = await requestApi<Invite>("/recruiter/interviews", {
        method: "POST",
        body: {
          title: data.get("title"),
          duration_minutes: Number(data.get("duration")),
          questions: questions.map((id) => data.get(id)),
          competencies: competencies.map((id) => ({ name: data.get(`${id}-name`), criteria: data.get(`${id}-criteria`) })),
        },
      });
      setInvite(`${window.location.origin}/interview/${result.id}#${result.candidate_token}`);
      refresh();
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(invite);
      setCopied(true);
    } catch {
      linkField.current?.focus();
      linkField.current?.select();
    }
  }

  return (
    <section className="card workspace-card" aria-labelledby="create-heading">
      <h2 id="create-heading">Create interview</h2>
      <form onSubmit={submit} className="form-stack">
        <div className="field-pair">
          <label className="field">Role<input name="title" maxLength={90} placeholder="Backend Engineer" required /></label>
          <label className="field">Duration (min)<input name="duration" type="number" min={2} max={30} defaultValue={3} required /></label>
        </div>
        <fieldset className="form-group">
          <legend>Core questions</legend>
          <p className="form-hint">Asked in this order, with up to one follow-up each.</p>
          {questions.map((id, index) => (
            <div key={id} className="field-with-action">
              <label className="field"><span className="sr-only">Question {index + 1}</span><textarea name={id} rows={2} minLength={5} maxLength={360} placeholder={`Question ${index + 1}`} required /></label>
              {questions.length > 1 && <button type="button" className="icon-button" aria-label={`Remove question ${index + 1}`} onClick={() => setQuestions(questions.filter((item) => item !== id))}><X size={16} aria-hidden /></button>}
            </div>
          ))}
          {questions.length < 8 && <button className="button button-plain" type="button" onClick={() => setQuestions([...questions, crypto.randomUUID()])}><Plus size={16} aria-hidden />Add question</button>}
        </fieldset>
        <fieldset className="form-group">
          <legend>Competency criteria</legend>
          <p className="form-hint">Describe the evidence you expect to hear.</p>
          {competencies.map((id, index) => (
            <div className="competency-fields" key={id}>
              <div className="field-with-action">
                <label className="field"><span className="sr-only">Competency {index + 1} name</span><input name={`${id}-name`} placeholder="Competency name" maxLength={90} required /></label>
                {competencies.length > 1 && <button type="button" className="icon-button" aria-label={`Remove competency ${index + 1}`} onClick={() => setCompetencies(competencies.filter((item) => item !== id))}><X size={16} aria-hidden /></button>}
              </div>
              <label className="field"><span className="sr-only">Competency {index + 1} criteria</span><textarea name={`${id}-criteria`} rows={2} minLength={5} maxLength={450} placeholder="What a strong answer demonstrates" required /></label>
            </div>
          ))}
          {competencies.length < 8 && <button className="button button-plain" type="button" onClick={() => setCompetencies([...competencies, crypto.randomUUID()])}><Plus size={16} aria-hidden />Add competency</button>}
        </fieldset>
        {error && <Notice warning>{error}</Notice>}
        <button className="button button-primary" disabled={busy}><Link2 size={17} aria-hidden />{busy ? "Creating…" : "Generate interview link"}</button>
      </form>
      {invite && (
        <div className="invite-panel">
          <label className="field">Candidate link<input ref={linkField} value={invite} readOnly onFocus={(event) => event.currentTarget.select()} /></label>
          <div className="button-row">
            <button className="button button-secondary" onClick={copy}>{copied ? <Check size={17} aria-hidden /> : <Copy size={17} aria-hidden />}{copied ? "Copied" : "Copy link"}</button>
            <a className="button button-plain" href={invite} target="_blank" rel="noopener noreferrer">Open link <ArrowRight size={17} aria-hidden /></a>
          </div>
        </div>
      )}
    </section>
  );
}

const states = { invited: "Invited", active: "In progress", complete: "Complete", incomplete: "Incomplete" };

function SessionList({ sessions, refresh }: { sessions: Session[]; refresh: () => void }) {
  return (
    <section className="card workspace-card" aria-labelledby="sessions-heading">
      <div className="section-heading"><h2 id="sessions-heading">Sessions</h2><button className="button button-plain" onClick={refresh}>Refresh</button></div>
      {sessions.length ? (
        <div className="table-scroll">
          <table>
            <thead><tr><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Review</th></tr></thead>
            <tbody>{sessions.map((session) => (
              <tr key={session.id}>
                <td><strong>{session.title}</strong><span className="table-meta">{session.duration_seconds / 60} min</span></td>
                <td><Status label={states[session.state]} tone={session.state === "incomplete" ? "amber" : session.state === "active" ? "blue" : "neutral"} /></td>
                <td>{isFinished(session.state) ? <Link href={`/review/${session.id}`} className="text-link">Open<span className="sr-only"> review for {session.title}</span></Link> : <span className="muted">Pending</span>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ) : <div className="empty-state"><strong>No interviews yet</strong><p>Generate an interview link to start a session.</p></div>}
    </section>
  );
}
