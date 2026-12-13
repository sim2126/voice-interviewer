# First Round

I built First Round for structured voice interviews with evidence-backed reviews. Recruiters set the role, questions, and rubric. Candidates consent before opening their microphone. The review shows the technical evidence and leaves the hiring decision to the hiring team.

- [Production](https://voice-interviewer-lake.vercel.app)
- [Architecture](https://voice-interviewer-lake.vercel.app/architecture)
- [Private source repository](https://github.com/sim2126/voice-interviewer)

The public demo opens a three-minute Backend Engineer interview and a private review for that session. The recruiter workspace uses a shared password. To grant source access, open the repository’s **Settings → Collaborators → Add people** and send the reviewer an invitation. [GitHub instructions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/inviting-collaborators-to-a-personal-repository)

## How it works

I use Next.js on Vercel for the UI, FastAPI and a separate LiveKit Agents worker on Railway, and private PostgreSQL. Browsers send audio directly to LiveKit. FastAPI checks consent and link scope before granting a short-lived microphone-only room token. It reserves one worker lease and sends a named dispatch. On refresh or restart, the browser can request recovery with the same link and server deadline. [LiveKit dispatch](https://docs.livekit.io/agents/server/agent-dispatch/)

The configured speech models are Gnani Prisma v2.5 streaming STT in `en-IN` and Timbre v2.5 TTS with Nalini and `en-IN`, pinned to `livekit-plugins-gnani==1.9.0`. GPT-4.1 mini via LiveKit Inference selects up to one follow-up per core question and evaluates finalized candidate turns. The model has no tools. I validate each quote against its exact candidate turn and discard unsupported results. [Gnani plugin](https://docs.gnani.ai/livekit/introduction) · [LiveKit Inference](https://docs.livekit.io/agents/models/inference/)

I store finalized text and keep session recording off. Agent speech is committed after playout finishes with the same connected listener, and interrupted prompts are omitted. A worker that loses its lease cannot write turns. A replacement can replay the current prompt. Pending evaluation jobs use separate leases, bounded retries, and conditional writes. If voice cannot recover, the interview ends as incomplete.

## Run locally

Use Python 3.12, `uv`, Node.js, npm, and PostgreSQL. Copy `.env.example` to `.env` in the repository root and supply real values for the service settings. For local use, FastAPI defaults to port 8000 and Next.js to port 3000. The frontend uses the local API by default. Set `NEXT_PUBLIC_API_ORIGIN` in `web/.env.local` if the API runs elsewhere.

In `backend`:

```sh
uv sync --extra voice
uv run python -m interviewer.migrate
uv run python -m interviewer.main
```

In another terminal in `backend`:

```sh
uv run python -m interviewer.worker start
```

In `web`:

```sh
npm ci
npm run dev
```

## Deploy from the CLI

I use the existing authenticated Vercel and Railway accounts. The Railway project is `first-round` and its environment is `production`. The services are `Postgres`, `api`, and `voice-worker`. Use the new project commands once for a fresh environment. [Railway CLI](https://docs.railway.com/cli/deploying)

```powershell
railway whoami
railway list
railway init --name first-round --workspace '<WORKSPACE_ID>'
railway add --database postgres
railway add --service api
railway add --service voice-worker
railway status
railway tcp-proxy list --service Postgres --environment production
railway domain --service api --environment production --port 8000
```

Link `web` to the correct Vercel project. The production alias reported by Vercel is the API’s `FRONTEND_ORIGIN`. On a fresh project, populate that setting when the alias is assigned.

```powershell
cd web
vercel whoami
vercel link --yes --project voice-interviewer --scope '<VERCEL_SCOPE>'
vercel env add NEXT_PUBLIC_API_ORIGIN production --value '<RAILWAY_API_ORIGIN>' --yes
vercel deploy --prod
cd ..
```

Set the private database reference and worker Dockerfile, then pass credentials from local environment variables over stdin. Keep `GNANI_API_KEY` on the worker. I use one API session secret and one strong recruiter password.

```powershell
railway variable set --service api --environment production --skip-deploys `
  'DATABASE_URL=${{Postgres.DATABASE_URL}}' 'PORT=8000' 'FRONTEND_ORIGIN=https://voice-interviewer-lake.vercel.app'
railway variable set --service voice-worker --environment production --skip-deploys `
  'DATABASE_URL=${{Postgres.DATABASE_URL}}' 'RAILWAY_DOCKERFILE_PATH=Dockerfile.worker'
foreach ($key in @('RECRUITER_PASSWORD', 'SESSION_SECRET')) {
  [Environment]::GetEnvironmentVariable($key) | railway variable set --stdin --service api --environment production --skip-deploys $key
}
foreach ($service in @('api', 'voice-worker')) {
  foreach ($key in @('LIVEKIT_URL', 'LIVEKIT_API_KEY', 'LIVEKIT_API_SECRET')) {
    [Environment]::GetEnvironmentVariable($key) | railway variable set --stdin --service $service --environment production --skip-deploys $key
  }
}
$env:GNANI_API_KEY | railway variable set --stdin --service voice-worker --environment production --skip-deploys GNANI_API_KEY
railway up ./backend --path-as-root --service api --environment production --detach
Invoke-RestMethod '<RAILWAY_API_ORIGIN>/ready'
railway up ./backend --path-as-root --service voice-worker --environment production --detach
railway service status --all --environment production
railway logs --service api --environment production --lines 30
railway logs --service voice-worker --environment production --lines 30
```

The API image applies versioned migrations under a PostgreSQL advisory lock before binding to `0.0.0.0:$PORT`. Check for `Applied migration` on a new database and a 200 from `/ready`. Check the worker logs separately for `LiveKit worker registered` and `voice_job_ready` when a candidate joins. Only the API gets a public Railway domain.

## Verification

I ran frontend lint, TypeScript checks, a production build, and six backend tests. The tests use real PostgreSQL and stub LiveKit dispatch. They cover consent, scoped grants, link isolation, concurrent demo caps, duplicate and stale turn writes, deadlines, exclusive evaluation, and invalid evidence. I used a desktop and a 390px browser viewport to check the recruiter form, consent and permission denial, link isolation, keyboard focus, and reduced motion. The evidence jump used a mocked review.

```sh
# In backend, with TEST_DATABASE_URL set to a disposable PostgreSQL instance
uv run ruff check interviewer tests
uv run pytest -q

# In web
npm run lint
npm run typecheck
npm run build
```

The voice worker logs provider failures, interruptions, reconnects, and the timing from finalized candidate input to worker speaking state. That metric ends before audio reaches the browser. I have zero verified live latency samples while provider access is pending. I did not run a 10,000-interview load test. The architecture page describes the proposed regional worker, quota, admission, database pooling, and evaluation queue design.

## Record the demo

The video is pending. I would use this 3–5 minute walkthrough on the production alias.

1. **0:00–0:30 · Workspace.** I set a Backend Engineer role, a three-minute duration, two questions, and a criterion for preventing duplicate writes. Generate the candidate link. Keep the password and link fragment out of the recording.
2. **0:30–2:45 · Candidate.** Start the public Backend Engineer demo in the same tab that will open its review. Show consent and the mic check. On the first question, say “I’d retry failed jobs with backoff and cap the attempts.” Pause for a follow-up about what happens if the first attempt already wrote to the database. Explain a stable job ID and a unique database constraint. Interrupt a prompt or refresh after a finalized answer and show the unchanged deadline. Answer the timeout question with a measurement and a next step.
3. **2:45–3:30 · Review.** Open the review and click a quote that jumps to its highlighted transcript turn. Point out an insufficient-evidence result if one is available.
4. **3:30–4:00 · Architecture.** Show the WebRTC path, worker recovery, and the proposed scale-out plan.
