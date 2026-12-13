export type SessionState = "invited" | "active" | "complete" | "incomplete";
export type ReviewState = "pending" | "working" | "ready" | "unavailable";

export interface Turn {
  id: string;
  sequence: number;
  speaker: "interviewer" | "candidate";
  text: string;
  question_index: number;
  prompt_kind: "core" | "follow_up";
}

export interface Interview {
  id: string;
  title: string;
  duration_seconds: number;
  question_number: number;
  question_count: number;
  question: string | null;
  question_kind: "core" | "follow_up";
  consented: boolean;
  state: SessionState;
  end_reason: string | null;
  remaining_ms: number;
  worker: "waiting" | "connected" | "recovering";
  voice_problem: string | null;
  turns: Turn[];
}

export interface Session {
  id: string;
  title: string;
  duration_seconds: number;
  state: SessionState;
  review_status: ReviewState | null;
}

export interface Invite {
  id: string;
  candidate_token: string;
  review_token: string | null;
}

export interface Evidence {
  turn_id: string;
  quote: string;
}

export interface Result {
  competency_id: string;
  result: "demonstrated" | "partial" | "insufficient";
  evidence: Evidence[];
}

export interface Review {
  id: string;
  title: string;
  state: SessionState;
  end_reason: string | null;
  status: ReviewState;
  rubric_version: number;
  audio_issues: boolean;
  competencies: { id: string; name: string; criteria: string }[];
  results: Result[] | null;
  turns: Turn[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function requestApi<T>(path: string, options: {
  method?: "GET" | "POST"; token?: string; body?: unknown; signal?: AbortSignal;
} = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, {
    method: options.method ?? "GET",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    headers,
    cache: "no-store",
    signal: options.signal,
  });
  if (!response.ok) {
    const json = await response.json().catch(() => null);
    const message = typeof json?.detail === "string" ? json.detail : "The service is temporarily unavailable. Try again.";
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function errorMessage(error: unknown, fallback = "Something went wrong. Try again.") {
  return error instanceof ApiError ? error.message : fallback;
}

type Capability = "candidate" | "review";

export function saveAccess(kind: Capability, id: string, token: string) {
  sessionStorage.setItem(`first-round:${kind}:${id}`, token);
}

export function readAccess(kind: Capability, id: string) {
  const fragment = window.location.hash.slice(1);
  if (/^[\w-]{43}$/.test(fragment)) {
    saveAccess(kind, id, fragment);
    history.replaceState(history.state, "", window.location.pathname + window.location.search);
    return fragment;
  }
  return sessionStorage.getItem(`first-round:${kind}:${id}`) ?? "";
}

export function isFinished(state: SessionState) {
  return state === "complete" || state === "incomplete";
}
