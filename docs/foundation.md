# Phase 1 handoff

## Audit at a39fc39

Main merged research PR #1 after bot updates c6acf4e and d998988. Remote branches also included research/ninja-2-evidence-driven-strategy, research/ninja-genesis-money-flow-discovery, research/ninja-opportunity-radar and research/ninja-revenue-pathfinder. The 45 data artifacts, 24 research documents and 29 research files cover models, evidence, probes and an offline recovery demo. Their 34 tests cover research only. No prior bot suite, CI, web client, migrations or checked-in infrastructure definition was found. No coverage percentage was measured.

The single Python entry point initializes TeleBot and Groq at import. Direct startup seeds seen IDs, starts a daemon thread polling Freelancehunt v2 projects every 300 seconds by category, resets the Telegram webhook, sends status and serves Flask. Importing Flask under Gunicorn skips that startup block. Running multiple replicas would split state and duplicate work. Runtime requests Python 3.13.4. requirements.txt supplies pyTelegramBotAPI, requests, dotenv, Groq/httpx, pytz, Flask and gunicorn. Poetry specifies Python 3.11 and aiogram instead. Its lock file contains shell instructions. Preserve production until dependency reconciliation is separately tested.

Telegram callbacks generate, regenerate, edit, cancel and approve pending proposals. Groq uses language-specific prompts and budget inputs. Seen IDs, project cache, pending drafts, sent IDs and daily/weekly counters are process-local. Restart loses them. No Mac server implementation is present. Legacy source has embedded nonempty configuration fallbacks including sensitive values. Rotate separately as agreed. Never copy these defaults. Callback authentication, Telegram sender authorization, token-bearing route logs and replay protection need review before broader access.

## Deployment boundaries

- web/src contains React pages, navigation, dashboard cards and Settings. Tailwind utilities and scoped presentation need no component framework for these controls. For a future Netlify site use base web, Node 24, build npm run build, publish dist. Keep privileged operations in lightweight Netlify functions.
- worker/jobs.py owns dispatch and the queue contract. local.py provides a volatile queue and validating stand-ins for polling, AI analysis, extraction and OCR. __main__.py schedules local polling and serves health. For a future separate Railway service use repo root, Python 3.13, start python -m worker, health /health. RAILWAY_ENVIRONMENT selects all interfaces and PORT selects the listener (8090 locally). POLL_SECONDS defaults to 300, minimum 60. Replace local scheduling when enabling Cron. Phase 1 never consumes remote jobs.
- Keep the legacy bot as the only live poller and submission path. Phase 2 should first shadow-read Freelancehunt GET /v2/projects and /v2/projects/{id} using server-held credentials, then upsert projects, own bids and competitor bids by owner and external ID. Compare pagination, rate limits, category filters and notification counts before cutting over a single poller. Move Telegram notifications to durable events with chat-to-owner mapping. Later extract contacts with source provenance, analyze competitors, version proposal drafts, then aggregate outcomes by client and period.

## Data and security

supabase/migrations/202612160001_foundation.sql references auth.users directly. Each owner has clients and projects, competitors and bids (null competitor means own), immutable-by-convention draft versions with strategy, human approvals in submissions, and timestamped outcomes. Attachments link to extracted documents and contacts. Analyses retain model and JSON results. Monitoring stores per-user configuration. Jobs record attempts and status. Timeline and queue indexes support history and dispatch. Composite references reject cross-owner links.

Authenticated roles read their own records via RLS and may create or adjust their own monitoring configuration. Anonymous users have no application grants. All other writes require a trusted backend. Verify the JWT and derive owner from its subject before any privileged query. The service role bypasses RLS. Private project-files objects use owner UUID/project UUID/random filename. Only owner reads are granted. Backend uploads must verify ownership, type and size. Never put tokens or raw documents into jobs.

Proposed retention before ingestion: purge completed jobs after 30 days and raw files, extracted text and contacts after 90 days unless retention is explicitly justified. Delete objects through Storage API before removing metadata or users. DB cascades cannot remove blobs. Keep outcome history until account deletion. Configure purge jobs and review legal requirements before collecting personal data.

## Contracts

Only the local health route, Settings probe, SQL definitions and existing bot routes exist in Phase 1. The following integration sequence defines the next adapters.

1. Web uses publishable apikey plus Supabase Auth bearer JWT. GET /rest/v1/projects?select=id,title and GET /rest/v1/jobs?id=eq.UUID&select=status,error_code return arrays, empty for hidden records. Settings probes GET /auth/v1/settings with public apikey only.
2. Supabase Cron should enqueue enabled monitors every minute when due. Insert jobs with owner_id, kind=poll, payload={} and dedupe_key built from kind and interval slot, ignoring owner/key conflicts. Future manual POST /.netlify/functions/jobs accepts {kind,project_id} or {kind,attachment_id} plus Idempotency-Key. Validate owned resources and allowlisted kinds. Return 202 {id,status}, 400 malformed, 401 invalid JWT, 403 forbidden, 429 throttled or 503 unavailable. Use {error_code,request_id} without provider details.
3. Worker alone uses server credentials for POST /rest/v1/rpc/claim_job with {}. Empty array means idle. One row includes id, owner_id, kind, payload and attempts. SKIP LOCKED leases for five minutes. Complete via POST /rest/v1/rpc/finish_job with {job_id,attempt,failure_code}, null on success. Empty result means lost lease. Expired leases retry up to three attempts and the next claim marks exhausted leases failed. Split long OCR tasks before enabling this limit. Explicit handler errors are terminal. Use idempotent writes and bounded backoff for temporary provider failures.
4. Telegram currently POSTs updates to the token path. Only an explicit send action with a pending draft should submit. Existing Mac GET /health precedes POST /webhook/submit with {project_id,url,message,days,price}. HTTP 200 means accepted. Mac POST /callback sends {status,message} with success, failed or error and receives {status:"ok"}. Never retry uncertain submissions automatically. Future web approval must verify an authenticated owner and exact draft version, persist a unique approval, then use the same trusted Mac adapter as Telegram. Require signed correlated callbacks and reconciliation before enabling it. No submit job exists.

## Configuration and future Supabase setup

Root .env.example lists bot-only TELEGRAM_BOT_TOKEN, FREELANCEHUNT_TOKEN, GROQ_API_KEY, CHAT_ID, RAILWAY_URL (webhook origin), MAC_SERVER_URL (Mac origin) and PORT (8080). Keep all in private server settings. Worker examples reserve SUPABASE_URL, SUPABASE_SECRET_KEY and FREELANCEHUNT_TOKEN for Phase 2. Never expose secret or service-role keys to Vite.

After separate authorization:

1. In Supabase Dashboard choose New project in the intended organization. Choose a development name and region, generate a database password in a password manager and wait for provisioning.
2. On a fresh development project open SQL Editor, run the entire migration once, then verify 13 public tables with RLS, both functions and the private project-files bucket. Check for overlapping Storage policies. For failures inspect the error and roll back the transaction before retrying.
3. Enable email authentication under Auth providers. Set Site URL to http://localhost:5173 and explicitly allow the intended local redirect. Add exact Netlify URLs only when known. Create two development users and verify owner isolation, denied anonymous reads and blocked cross-user object access with their respective JWTs before ingesting data.
4. Copy web/.env.example to web/.env.local. From Connect and API Keys set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY. Restart Vite and use Settings → Check connection. This checks Auth reachability only. Add sign-in and session handling before authenticated reads.
5. When Phase 2 adapters exist, inject server settings into the separate Worker and functions, verify claim/finish in development and only then enable Cron. Leave production, Telegram webhooks and Mac configuration unchanged.
