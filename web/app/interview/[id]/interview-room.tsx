"use client";

import { ArrowRight, Clock3, Headphones, Mic, MicOff, ShieldCheck, Square, Volume2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Header, Loading, Notice, Status } from "@/components/shell";
import { Transcript } from "@/components/transcript";
import { ApiError, errorMessage, isFinished, readAccess, requestApi, type Interview } from "@/lib/api";
import { useVoiceRoom } from "@/lib/use-voice-room";

function formatTime(milliseconds: number) {
  const seconds = Math.ceil(Math.max(0, milliseconds) / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function useMeter(track: MediaStreamTrack | null) {
  const [level, setLevel] = useState(0);
  useEffect(() => {
    if (!track || typeof AudioContext === "undefined") return;
    const audio = new AudioContext();
    const input = audio.createMediaStreamSource(new MediaStream([track]));
    const analyser = audio.createAnalyser();
    analyser.fftSize = 512;
    input.connect(analyser);
    void audio.resume().catch(() => {});
    const data = new Float32Array(analyser.fftSize);
    const interval = setInterval(() => {
      analyser.getFloatTimeDomainData(data);
      const rms = Math.sqrt(data.reduce((total, sample) => total + sample * sample, 0) / data.length);
      setLevel(Math.min(100, Math.round(rms * 450)));
    }, 84);
    return () => {
      clearInterval(interval);
      input.disconnect();
      void audio.close().catch(() => {});
    };
  }, [track]);
  return track ? level : 0;
}

export function InterviewRoom({ id }: { id: string }) {
  const [interview, setInterview] = useState<Interview | null>(null);
  const [token, setToken] = useState("");
  const [hasReview, setHasReview] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [preview, setPreview] = useState<MediaStreamTrack | null>(null);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const [busy, setBusy] = useState(false);
  const [remaining, setRemaining] = useState(0);
  const [reload, setReload] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const clock = useRef(0);
  const autoAttempted = useRef(false);
  const meter = useMeter(preview);
  const voice = useVoiceRoom(id);
  const path = `/interviews/${id}`;
  const finished = interview && isFinished(interview.state);
  const active = interview?.state === "active";
  const { close, connection, hasAgent } = voice;

  useEffect(() => {
    const controller = new AbortController();
    let timeout: ReturnType<typeof setTimeout>;
    async function poll() {
      const access = readAccess("candidate", id);
      setToken(access);
      setHasReview(!!sessionStorage.getItem(`first-round:review:${id}`));
      if (!access) {
        setInvalid(true);
        return;
      }
      try {
        const snapshot = await requestApi<Interview>(path, { token: access, signal: controller.signal });
        if (controller.signal.aborted) return;
        setInterview(snapshot);
        setRefreshing(false);
        clock.current = performance.now() + snapshot.remaining_ms;
        setRemaining(snapshot.remaining_ms);
        if (!isFinished(snapshot.state)) timeout = setTimeout(poll, snapshot.state === "active" ? 1200 : 4000);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && (error.status === 404 || error.status === 422)) setInvalid(true);
        else {
          setRefreshing(true);
          timeout = setTimeout(poll, 3000);
        }
      }
    }
    void Promise.resolve().then(() => {
      if (!controller.signal.aborted) void poll();
    });
    return () => { controller.abort(); clearTimeout(timeout); };
  }, [id, path, reload]);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setRemaining(Math.max(0, clock.current - performance.now())), 250);
    return () => clearInterval(timer);
  }, [active]);

  useEffect(() => {
    if (finished || (active && remaining === 0)) close();
  }, [active, remaining, finished, close]);

  useEffect(() => {
    if (!active || !token || connection !== "online" || (hasAgent && interview.worker === "connected")) return;
    const timer = setInterval(() => {
      void requestApi(`${path}/recover`, { method: "POST", token }).catch(() => {});
    }, 5000);
    return () => clearInterval(timer);
  }, [active, connection, hasAgent, interview?.worker, path, token]);

  const resumeOnRefresh = useEffectEvent(() => {
    if (!interview?.consented || !active || !token || autoAttempted.current ||
        !sessionStorage.getItem(`first-round:joined:${id}`)) return;
    autoAttempted.current = true;
    void navigator.permissions?.query({ name: "microphone" as PermissionName }).then((permission) => {
      if (permission.state === "granted") void begin();
    }).catch(() => {});
  });

  useEffect(() => { resumeOnRefresh(); }, [active, token]);

  async function check() {
    setError("");
    setBusy(true);
    try {
      if (!interview?.consented) await requestApi(`${path}/consent`, { method: "POST", token, body: { accepted } });
      const track = await voice.checkMic();
      setPreview(track.mediaStreamTrack);
    } catch (error) {
      setError(errorMessage(error, "Allow microphone access in your browser and try again."));
    } finally {
      setBusy(false);
    }
  }

  async function begin() {
    autoAttempted.current = true;
    setError("");
    setBusy(true);
    try {
      await voice.connect(token);
      setPreview(null);
      sessionStorage.setItem(`first-round:joined:${id}`, "yes");
    } catch (error) {
      setPreview(null);
      setError(errorMessage(error, "Could not connect to voice. Check your microphone and try again."));
    } finally {
      setBusy(false);
      setReload((value) => value + 1);
    }
  }

  async function recover() {
    if (connection !== "online" || voice.micBlocked) {
      await begin();
      return;
    }
    setBusy(true);
    setError("");
    try {
      await requestApi(`${path}/recover`, { method: "POST", token });
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function end() {
    dialog.current?.close();
    setBusy(true);
    setError("");
    try {
      await requestApi(`${path}/end`, { method: "POST", token });
      close();
      setReload((value) => value + 1);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  if (!interview || invalid) return (
    <>
      <Header compact />
      <main className="page" id="main" tabIndex={-1}>
        {invalid ? <section className="card compact-card"><h1>Interview unavailable</h1><p className="muted">Open the original interview link or ask the hiring team for a new one.</p><Link href="/" className="button button-secondary">Back to interviews</Link></section>
          : refreshing ? <section className="card compact-card"><h1>Could not load interview</h1><Notice warning>Checking the connection.</Notice><button className="button button-secondary" onClick={() => setReload((value) => value + 1)}>Try again</button></section>
          : <Loading>Loading interview…</Loading>}
      </main>
    </>
  );

  if (finished) return (
    <>
      <Header compact />
      <main className="page" id="main" tabIndex={-1}>
        <section className="card compact-card">
          <Status label={interview.state === "complete" ? "Complete" : "Incomplete"} tone={interview.state === "complete" ? "blue" : "amber"} />
          <h1>{interview.state === "complete" ? "Interview complete" : "Interview ended"}</h1>
          <p className="muted">{interview.end_reason === "deadline" ? "Your time is up. Finalized answers were saved." : interview.end_reason === "voice" ? "Voice could not reconnect. Finalized answers were saved." : "Finalized answers have been saved for review."}</p>
          {hasReview ? <Link className="button button-primary" href={`/review/${id}`}>Open review <ArrowRight size={17} aria-hidden /></Link> : <Link className="button button-secondary" href="/">Done</Link>}
        </section>
      </main>
    </>
  );

  if (!active) return (
    <>
      <Header compact />
      <main className="page setup-page" id="main" tabIndex={-1}>
        <div className="page-title"><h1>{interview.title}</h1><div className="role-meta"><span><Clock3 size={17} aria-hidden />{interview.duration_seconds / 60} minutes</span><span>{interview.question_count} core {interview.question_count === 1 ? "question" : "questions"}</span></div></div>
        <section className="card setup-card" aria-labelledby="consent-heading">
          <div className="feature-icon"><ShieldCheck size={22} aria-hidden /></div>
          <div><h2 id="consent-heading">Before you start</h2><p className="muted">You’ll speak with an AI interviewer. The hiring team can see your transcript and review. Raw audio recording is off.</p></div>
          {!interview.consented ? <label className="consent-choice"><input type="checkbox" checked={accepted} onChange={(event) => setAccepted(event.target.checked)} /><span>I consent to microphone access and transcription for this interview.</span></label>
            : <Status label="Consent saved" tone="blue" />}
          {error && <Notice warning>{voice.micBlocked ? <><strong>Mic blocked. </strong>Allow microphone access in your browser and try again.</> : error}</Notice>}
          {preview && !voice.micBlocked && <MicCheck meter={meter} />}
          <div className="button-row">
            {preview && !voice.micBlocked ? <button className="button button-primary" disabled={busy} onClick={begin}>{busy ? "Connecting…" : "Start interview"}<ArrowRight size={17} aria-hidden /></button>
              : <button className="button button-primary" disabled={busy || (!accepted && !interview.consented)} onClick={check}><Mic size={17} aria-hidden />{busy ? "Checking…" : voice.micBlocked ? "Retry mic check" : "Check microphone"}</button>}
          </div>
        </section>
      </main>
    </>
  );

  const connected = connection === "online" && hasAgent && interview.worker === "connected" && !refreshing;
  const status = remaining === 0 ? "Time is up" : voice.micBlocked ? "Mic blocked" : voice.audioBlocked ? "Audio blocked" :
    interview.voice_problem === "transcription" ? "Speech unavailable" :
    connected ? voice.agentState === "speaking" ? "Interviewer speaking" : voice.muted ? "Mic muted" : voice.agentState === "thinking" ? "Preparing question" : "Listening" :
      connection === "joining" || (connection === "online" && interview.worker === "waiting") ? "Connecting" : "Reconnecting";
  const needsRetry = connection === "disconnected" || connection === "idle" || (connection === "online" && !connected && interview.worker !== "waiting") || voice.micBlocked;

  return (
    <>
      <Header compact>
        <div className="room-header-state">
          <div role="status" aria-live="polite"><Status label={status} tone={connected && !voice.micBlocked && !voice.audioBlocked ? "blue" : "neutral"} /></div>
          <span className="room-clock" aria-label={`${formatTime(remaining)} remaining`}><Clock3 size={17} aria-hidden />{formatTime(remaining)}</span>
        </div>
      </Header>
      <main className="page room-page" id="main" tabIndex={-1}>
        <div className="room-roletitle">{interview.title}</div>
        <div className="room-grid">
          <div className="room-primary">
            <section className="card question-card" aria-labelledby="current-question">
              <div className="question-progress">
                <span>Question {interview.question_number} of {interview.question_count}{interview.question_kind === "follow_up" ? " · Follow-up" : ""}</span>
                <progress value={interview.question_number} max={interview.question_count} aria-label="Question progress" />
              </div>
              <h1 id="current-question">{interview.question}</h1>
              <div className="question-controls">
                <button className="button button-secondary" disabled={(connection !== "online" && connection !== "reconnecting") || voice.micBlocked || remaining === 0} aria-pressed={voice.muted} onClick={() => void voice.toggleMute().catch(() => setError("Could not change your microphone. Try reconnecting."))}>{voice.muted ? <MicOff size={18} aria-hidden /> : <Mic size={18} aria-hidden />}{voice.muted ? "Unmute" : "Mute"}</button>
                <button className="button button-secondary end-button" disabled={busy || remaining === 0} onClick={() => dialog.current?.showModal()}><Square size={16} aria-hidden />End interview</button>
              </div>
            </section>
            {remaining === 0 && <Notice>The interview has reached its time limit. Saving the final state.</Notice>}
            {error && <Notice warning>{error}</Notice>}
            {interview.voice_problem === "transcription" && <Notice warning>Speech could not be transcribed. Pause briefly and try your answer again.</Notice>}
            {voice.audioBlocked && <div className="card recovery-card"><div><strong>Enable interviewer audio</strong><p className="muted">Your browser paused audio playback.</p></div><button className="button button-primary" onClick={() => void voice.enableAudio().catch(() => setError("Could not enable audio. Check browser settings."))}><Volume2 size={18} aria-hidden />Enable audio</button></div>}
            {needsRetry && remaining > 0 && !voice.audioBlocked && <div className="card recovery-card"><div><strong>{voice.micBlocked ? "Microphone unavailable" : "Rejoin the interview"}</strong><p className="muted">Your answers are saved and the clock is still running.</p></div><button className="button button-primary" disabled={busy} onClick={recover}>{busy ? "Connecting…" : "Retry connection"}</button></div>}
          </div>
          <Transcript turns={interview.turns} personal />
        </div>
        <dialog ref={dialog} aria-labelledby="end-heading">
          <h2 id="end-heading">End this interview?</h2>
          <p className="muted">The hiring team will receive the finalized answers you’ve given so far.</p>
          <div className="button-row">
            <button className="button button-secondary" onClick={() => dialog.current?.close()}>Keep going</button>
            <button className="button button-danger" onClick={end}>End interview</button>
          </div>
        </dialog>
      </main>
    </>
  );
}

function MicCheck({ meter }: { meter: number }) {
  return (
    <div className="mic-check">
      <Headphones size={20} aria-hidden />
      <div><strong>Microphone connected</strong><p>Speak to check your input level.</p></div>
      <meter min={0} max={100} value={meter} aria-label="Microphone input level" />
    </div>
  );
}
