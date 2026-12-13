import { ArrowRight, Cloud, Database, Earth, Headphones, Mic, PanelsTopLeft, Server } from "lucide-react";
import type { Metadata } from "next";
import { Header } from "@/components/shell";

export const metadata: Metadata = { title: "Architecture" };

const sequence = [
  { from: "Browser", to: "FastAPI → Postgres", action: "Save consent, start the deadline, and reserve one worker claim." },
  { from: "FastAPI", to: "LiveKit Cloud", action: "Dispatch the named worker and return a scoped room token." },
  { from: "Browser", to: "LiveKit ↔ Worker", action: "Send microphone audio directly and receive the interviewer’s speech." },
  { from: "Worker", to: "Postgres", action: "Commit finalized turns in order. Stop playback on speech and omit interrupted prompts." },
  { from: "Browser → FastAPI", to: "Postgres → LiveKit", action: "Restore state on refresh. Dispatch a replacement when the worker claim expires." },
  { from: "FastAPI", to: "Postgres", action: "Close at the deadline, claim the review job, and save validated evidence." },
];

export default function Architecture() {
  return (
    <>
      <Header />
      <main className="page architecture-page" id="main" tabIndex={-1}>
        <div className="page-title"><h1>Architecture</h1><p>I keep browser audio on WebRTC and interview state in Postgres.</p></div>
        <figure className="card diagram-card">
          <figcaption><h2>Deployment</h2></figcaption>
          <div className="deployment-graph" aria-label="Control and storage path">
            <div className="graph-node"><PanelsTopLeft size={21} aria-hidden /><div><strong>Browser</strong><span>Next.js on Vercel</span></div></div>
            <div className="graph-edge"><span>HTTPS</span><ArrowRight size={20} aria-hidden /></div>
            <div className="graph-node"><Server size={21} aria-hidden /><div><strong>FastAPI</strong><span>Railway · Public API</span></div></div>
            <div className="graph-edge"><span>Private network</span><ArrowRight size={20} aria-hidden /></div>
            <div className="graph-node"><Database size={21} aria-hidden /><div><strong>Postgres</strong><span>Railway · Private data</span></div></div>
          </div>
          <div className="deployment-graph" aria-label="Live audio path">
            <div className="graph-node"><Mic size={21} aria-hidden /><div><strong>Browser audio</strong><span>Microphone and speakers</span></div></div>
            <div className="graph-edge"><span>WebRTC</span><ArrowRight size={20} aria-hidden /></div>
            <div className="graph-node"><Cloud size={21} aria-hidden /><div><strong>LiveKit Cloud</strong><span>Media and agent dispatch</span></div></div>
            <div className="graph-edge"><span>Live audio</span><ArrowRight size={20} aria-hidden /></div>
            <div className="graph-node"><Headphones size={21} aria-hidden /><div><strong>Voice worker</strong><span>Railway · LiveKit Agents</span></div></div>
          </div>
          <p className="muted diagram-caption">FastAPI dispatches through LiveKit. The worker calls speech and reasoning models through LiveKit Inference, then writes finalized turns to Postgres on Railway’s private network.</p>
        </figure>
        <figure className="card diagram-card">
          <figcaption><h2>Interview sequence</h2></figcaption>
          <ol className="sequence">
            {sequence.map((step) => <li key={step.action}><div className="sequence-route"><span>{step.from}</span><ArrowRight size={16} aria-hidden /><span>{step.to}</span></div><p>{step.action}</p></li>)}
          </ol>
        </figure>
        <div className="architecture-grid">
          <section className="card diagram-card">
            <h2>Voice and evidence</h2>
            <dl className="spec-list">
              <div><dt>Speech recognition</dt><dd>Deepgram Nova-3, streaming Indian English</dd></div>
              <div><dt>Speech synthesis</dt><dd>Cartesia Sonic-3, English</dd></div>
              <div><dt>Follow-ups and review</dt><dd>GPT-4.1 mini via LiveKit Inference</dd></div>
            </dl>
            <p className="muted">I deployed the speech fallback while the Gnani credential value was unavailable. The worker retains Gnani support. I store finalized text and disable session recording.</p>
          </section>
          <section className="card diagram-card">
            <h2>Recovery and measurement</h2>
            <p className="muted">A short worker lease limits writes to its current owner. A replacement can replay a pending prompt and continue from the committed question state.</p>
            <p className="muted">I log provider errors, interruptions, reconnects, and time from finalized candidate input to the worker’s speaking state. This measurement ends before browser playback.</p>
            <p className="muted">I verified the web app and API, the worker’s LiveKit registration, and direct checks of the deployed speech models.</p>
          </section>
        </div>
        <section className="card diagram-card scale-card">
          <div className="feature-icon"><Earth size={21} aria-hidden /></div>
          <div><h2>Proposed path to 10,000 concurrent interviews</h2><p className="muted">The baseline uses one API service, one voice worker service, and one Postgres instance.</p></div>
          <ul>
            <li>Place workers near LiveKit media regions and scale on active rooms, CPU, and provider latency.</li>
            <li>Reserve STT, TTS, and inference quotas per region. Admit sessions only when a worker and provider capacity are available.</li>
            <li>Use transaction pooling for short, fenced Postgres writes. Partition interview data by region and keep reports off the live write path.</li>
            <li>Move evaluation to a separately scaled queue with per-interview idempotency and bounded retries.</li>
          </ul>
        </section>
      </main>
    </>
  );
}
