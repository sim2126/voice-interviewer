"use client";

import { ArrowDownRight, Check, ChevronLeft, Clock3 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Loading, Notice, Status } from "@/components/shell";
import { Transcript } from "@/components/transcript";
import { ApiError, errorMessage, readAccess, requestApi, type Evidence, type Review } from "@/lib/api";

const resultLabels = { demonstrated: "Demonstrated", partial: "Partial evidence", insufficient: "Insufficient evidence" };

export function ReviewPage({ id }: { id: string }) {
  const [review, setReview] = useState<Review | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(false);
  const [loadNumber, setLoadNumber] = useState(0);
  const [evidence, setEvidence] = useState<Evidence>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      const access = readAccess("review", id);
      setToken(access);
      try {
        const result = await requestApi<Review>(`/reviews/${id}`, { token: access, signal: controller.signal });
        if (controller.signal.aborted) return;
        setReview(result);
        setError("");
        if (result.status === "pending" || result.status === "working") timer = setTimeout(load, 1800);
      } catch (error) {
        if (controller.signal.aborted) return;
        setMissing(error instanceof ApiError && error.status === 404);
        setError(errorMessage(error, "Could not load the review. Try again."));
      }
    }
    void Promise.resolve().then(() => { if (!controller.signal.aborted) void load(); });
    return () => { controller.abort(); clearTimeout(timer); };
  }, [id, loadNumber]);

  useEffect(() => {
    if (!evidence) return;
    const turn = document.getElementById(`turn-${evidence.turn_id}`);
    turn?.focus({ preventScroll: true });
    turn?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [evidence]);

  async function retry() {
    setBusy(true);
    setError("");
    try {
      setReview(await requestApi<Review>(`/reviews/${id}/retry`, { method: "POST", token }));
      setLoadNumber((value) => value + 1);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  if (!review) return error ? (
    <section className="card compact-card"><h1>Review unavailable</h1><p className="muted">{error}</p>
      {missing ? <Link className="button button-secondary" href="/workspace">Open recruiter workspace</Link> : <button className="button button-secondary" onClick={() => setLoadNumber((value) => value + 1)}>Try again</button>}
    </section>
  ) : <Loading>Loading review…</Loading>;

  const results = new Map(review.results?.map((item) => [item.competency_id, item]));
  const demonstrated = review.competencies.filter((item) => results.get(item.id)?.result === "demonstrated");
  const missingEvidence = review.competencies.filter((item) => results.get(item.id)?.result !== "demonstrated");

  return (
    <>
      <Link className="back-link" href={token ? "/" : "/workspace"}><ChevronLeft size={17} aria-hidden />{token ? "Interviews" : "Recruiter workspace"}</Link>
      <div className="page-title title-row">
        <div><h1>{review.title} review</h1><p>Rubric version {review.rubric_version} · Hiring decisions are made by the hiring team.</p></div>
        <Status label={review.state === "complete" ? "Complete" : "Incomplete"} tone={review.state === "complete" ? "blue" : "amber"} />
      </div>
      {review.audio_issues && <Notice warning>Voice issues were detected. Review the available evidence before drawing conclusions.</Notice>}
      {error && <Notice warning>{error}</Notice>}
      {review.status === "ready" ? (
        <div className="summary-grid">
          <section className="card summary-card"><h2><Check size={18} aria-hidden />What was demonstrated</h2>
            {demonstrated.length ? <ul>{demonstrated.map((item) => <li key={item.id}>{item.name}</li>)}</ul> : <p className="muted">No competency has enough evidence to mark as demonstrated.</p>}
          </section>
          <section className="card summary-card"><h2><ArrowDownRight size={18} aria-hidden />What’s missing</h2>
            {missingEvidence.length ? <ul>{missingEvidence.map((item) => <li key={item.id}>{item.name}<span className="muted"> · {resultLabels[results.get(item.id)?.result ?? "insufficient"]}</span></li>)}</ul> : <p className="muted">Every competency has supporting evidence.</p>}
          </section>
        </div>
      ) : review.status === "unavailable" ? (
        <section className="card recovery-card"><div><h2>Evaluation unavailable</h2><p className="muted">The transcript is available below.</p></div><button className="button button-secondary" disabled={busy} onClick={retry}>Retry evaluation</button></section>
      ) : <section className="card compact-card pending-review"><Loading>Preparing the evidence review…</Loading></section>}
      <div className="review-grid">
        {review.status === "ready" && <div className="competency-list">
          {review.competencies.map((item) => {
            const assessment = results.get(item.id);
            const result = assessment?.result ?? "insufficient";
            return (
              <section className="card competency-card" key={item.id}>
                <div className="section-heading"><h2>{item.name}</h2><Status label={resultLabels[result]} tone={result === "demonstrated" ? "blue" : "neutral"} /></div>
                <p className="muted">{item.criteria}</p>
                {assessment?.evidence.map((quote) => {
                  const turnNumber = review.turns.find((turn) => turn.id === quote.turn_id)?.sequence;
                  return <button key={quote.turn_id + quote.quote} className="evidence-link" onClick={() => setEvidence({ ...quote })}><span>“{quote.quote}”</span><span className="evidence-source">Turn {turnNumber} <ArrowDownRight size={15} aria-hidden /></span></button>;
                })}
              </section>
            );
          })}
        </div>}
        <Transcript turns={review.turns} highlight={evidence} />
      </div>
      {review.state === "incomplete" && <p className="review-note"><Clock3 size={16} aria-hidden />This interview ended before all core questions were answered.</p>}
    </>
  );
}
