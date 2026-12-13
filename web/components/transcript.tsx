import type { Evidence, Turn } from "@/lib/api";

export function Transcript({ turns, highlight, personal = false }: { turns: Turn[]; highlight?: Evidence; personal?: boolean }) {
  return (
    <section className="card transcript-card" aria-labelledby="transcript-heading">
      <div className="section-heading">
        <h2 id="transcript-heading">Transcript</h2>
        {turns.length > 0 && <span className="muted count">{turns.length} {turns.length === 1 ? "turn" : "turns"}</span>}
      </div>
      {!turns.length && <p className="transcript-empty">{personal ? "Finalized speech appears here." : "No finalized turns are available."}</p>}
      <ol className="transcript-list">
        {turns.map((turn) => {
          const quote = highlight?.turn_id === turn.id ? highlight.quote : "";
          const index = quote ? turn.text.indexOf(quote) : -1;
          return (
            <li key={turn.id} id={`turn-${turn.id}`} tabIndex={-1} className={index >= 0 ? "turn turn-highlight" : "turn"}>
              <div className="turn-meta"><strong>{turn.speaker === "interviewer" ? "Interviewer" : personal ? "You" : "Candidate"}</strong><span>Turn {turn.sequence}</span></div>
              <p>{index >= 0 ? <>{turn.text.slice(0, index)}<mark>{quote}</mark>{turn.text.slice(index + quote.length)}</> : turn.text}</p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
