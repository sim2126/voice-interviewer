import { ArrowUpRight, Clock3, FileText, Headphones, LockKeyhole, Mic } from "lucide-react";
import Link from "next/link";
import { DemoButton } from "@/components/demo-button";
import { Header } from "@/components/shell";

export default function Home() {
  return (
    <>
      <Header />
      <main className="page home-page" id="main" tabIndex={-1}>
        <div className="page-title">
          <h1>Interviews</h1>
          <p>Run a first-round technical interview and review the evidence.</p>
        </div>
        <div className="home-grid">
          <section className="card home-card" aria-labelledby="demo-heading">
            <div className="feature-icon"><Headphones size={22} aria-hidden /></div>
            <div>
              <h2 id="demo-heading">Candidate demo</h2>
              <p className="muted">Answer two technical questions and see your transcript-backed review.</p>
            </div>
            <div className="sample-role">
              <div className="sample-role-icon"><Mic size={19} aria-hidden /></div>
              <div>
                <strong>Backend Engineer</strong>
                <div className="role-meta"><span><Clock3 size={15} aria-hidden />3 minutes</span><span><FileText size={15} aria-hidden />2 core questions</span></div>
              </div>
            </div>
            <DemoButton />
          </section>
          <section className="card home-card" aria-labelledby="workspace-heading">
            <div className="feature-icon feature-neutral"><LockKeyhole size={21} aria-hidden /></div>
            <div>
              <h2 id="workspace-heading">Recruiter workspace</h2>
              <p className="muted">Set the questions and rubric for a role, share a candidate link, and open completed reviews.</p>
            </div>
            <Link className="button button-secondary" href="/workspace">
              Open workspace <ArrowUpRight size={17} aria-hidden />
            </Link>
          </section>
        </div>
      </main>
    </>
  );
}
