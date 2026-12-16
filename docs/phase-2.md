# Phase 2 development runbook

The React client uses Supabase Auth, RLS and a small authenticated RPC. Railway runs one Python consumer. Netlify serves static assets. No Netlify function needs a service credential or a background loop. Telegram and Mac are outside this data flow.

## Database and Auth

1. Select an approved **development** project. The supplied project ref qpqvnkyrgjiigifryhop (eu-central-1) was reported to have the foundation installed. Confirm the project and obtain approval before changing any remote database. Use a separate disposable project if the target holds production data.
2. For a blank project only, run supabase/migrations/202612160001_foundation.sql in SQL Editor. Never replay it on an existing installation. Run the read-only supabase/check_foundation.sql before Phase 2. Expect no rows. It checks the 13 table column signatures, RLS and owner-policy markers, private bucket, policy presence and RPC privileges. Inspect any differences and compare functions, indexes, constraints and policy bodies with the foundation file before continuing. The check is not a full schema diff.
3. After approval and backup, run only supabase/migrations/202612160002_shadow_sync.sql in SQL Editor as project administrator. It adds sync_accounts, bid_history_versions, job counters, source fields, indexes, page checkpoints and scheduling RPCs. It narrows claim_job() to linked poll jobs and preserves finish_job(). It does not install Cron or register an account. Verify RLS on both new tables, the history trigger and authenticated access only to request_sync() among the new RPCs. Revoke unexpected custom grants if found before launch.
4. Enable Email under Authentication providers. Require confirmation, configure development SMTP, set Site URL to the exact development web origin and allow the exact local and deployed origins with trailing slash under Redirect URLs. Default local origin is http://localhost:5173. Keep standard confirmation and recovery link templates. The browser handles implicit Auth callbacks at the root before loading hash routes.
5. Register, confirm and sign in with two test users. Test reload, logout and password reset. Verify user B sees none of A's records, cannot change A's monitoring preferences or invoke service RPCs. Check Storage access separately. Do not use editable Auth metadata to establish ownership.

## Web and Netlify

Use Node 24. From web/ run npm ci, create .env.local using .env.example and run npm run dev. In Netlify create a separate development site for this branch, base directory web, build command npm run build, publish directory dist. Configure Node 24 and these two build variables only for application access, then rebuild.

| Variable | Source |
|---|---|
| VITE_SUPABASE_URL | Project URL from Connect |
| VITE_SUPABASE_PUBLISHABLE_KEY | API Keys → publishable key (sb_publishable_ prefix) |

Vite embeds these values in the bundle. Keep server keys out of the site. The client uses persistent sessions and automatic refresh. Hash navigation requires no server rewrite. Dashboard totals count stored projects, own bids and competitors visible through RLS. Status refreshes every 15 seconds. Record pages use server-side search, filters and 15-row pages.

## Linking a development account

The current deployment has one Freelancehunt token. Link **only its verified owner**. Additional signed-up users have isolated workspaces and can save settings but cannot use that token. In SQL Editor, after approval, substitute the Auth user UUID and the numeric freelancer ID verified independently with the owner. Never put the token in SQL.

```sql
insert into public.sync_accounts(owner_id,freelancer_id,manual_allowed)
values ('<verified-auth-user-uuid>', <numeric-freelancer-id>, true);
```

The browser cannot provision this mapping. Each run checks GET /my/profile against it. The database checks ownership again on each page. Do not repoint an existing workspace at a different account. Multiple tokens would require a server-side per-owner credential store.

## Railway and local Worker

Use a dedicated Railway service from the repository root, Python 3.13, one replica. Override dependency installation with `python -m pip install -r worker/requirements.txt`. If the builder detects legacy Poetry metadata, use the supplied worker/Dockerfile with repository root as build context. Start command `python -m worker --shadow`, health path /health. Do not change the legacy Railway service. Default dry-run needs no external services.

| Server setting | Meaning |
|---|---|
| SUPABASE_URL | Development project HTTPS URL |
| SUPABASE_SECRET_KEY | Server-only sb_secret_ key, sent in apikey header |
| FREELANCEHUNT_TOKEN | Server-only bearer token for the verified development owner |
| FREELANCEHUNT_API_URL | HTTPS API root, defaults to https://api.freelancehunt.com/v2 |
| POLL_SECONDS | Seconds between queue checks, 1–3600, default 10 in shadow and 300 offline |
| PORT | Railway-provided HTTP port, locally 8090 |

Railway injects RAILWAY_ENVIRONMENT for binding to all interfaces. Locally export variables securely in the process environment. The worker does not read the bot's dotenv file. Do not copy legacy defaults or log headers.

```sh
python3.13 -m venv .venv-worker
.venv-worker/bin/python -m pip install -r worker/requirements.txt
.venv-worker/bin/python -m worker --once
# Only with an approved development account and queued manual request
.venv-worker/bin/python -m worker --shadow --once
```

## Manual sync and monitoring

Leave automatic monitoring off. In Settings save a small list of numeric skill IDs, e.g. 86. Empty means all projects. Use **Sync once** on the linked development user. This calls request_sync() with no tenant input. One outstanding run and a minimum 60-second request gap are enforced by PostgreSQL. Check job status, processed rows, skipped items and completion time. Processed counts page mutations, including repeated project details. It is not a unique record count. Compare stored external IDs, skill selection, own bid identity, timestamps, budget and visible competitor bids with the existing bot for the same window. Repeat the run and verify unique records and unchanged bid history.

Monitoring defaults to disabled. Preferences use RLS and require a minimum 60-second interval. Only after separate approval in an isolated development project enable Supabase Cron (pg_cron) and register the following **once** as administrator. Never schedule this against the live bot's production feed during shadow testing.

```sql
select cron.schedule('ninja-development-polls','* * * *','select public.schedule_polls()');
```

Enable monitoring only for the intended test account. Cron checks elapsed time from the last request each minute. Existing runs keep their category snapshot. Turning monitoring off stops scheduled processing at the next page boundary. To stop scheduling, disable monitoring and run `select cron.unschedule('ninja-development-polls')` if registered. Revoke manual access by setting manual_allowed=false. Stop the consumer before unlinking an account.

## Synchronization contract

- Read-only GET /my/profile, /my/bids, /projects, /projects/{id} and /projects/{id}/bids under v2. Use filter[skill_id] for category selection and page[number] for traversal. Only a sequential number from links.next is used. Never forward credentials to pagination URLs. Connect/read timeouts are 5/20 seconds. Pace calls and try at most three times on network failures, 408, 429 or 5xx. Long Retry-After values defer the job, with a one-hour cap.
- Own bids come from /my/bids. Match project bidders by freelancer ID against the verified account. Skip unidentified bidders and count inaccessible detail/bid pages (403/404). Visibility depends on provider permissions. Own bid history can reference projects outside monitored categories. Competitor coverage is limited to visible bids on listed projects. Missing records never imply deletion.
- The Worker calls PostgREST /rest/v1/rpc/claim_job with an empty object. Each save_page call atomically upserts one page by owner and external ID, renews the five-minute lease and stores the next phase, page, category index and pending IDs in jobs.payload.cursor. The database rejects wrong identities, expired writes and stale attempts. Bid changes retain previous values. Partial responses preserve known non-null data. New projects arriving during numbered pagination can shift page boundaries. Subsequent scans reconcile by ID.
- retry_poll defers transient errors. finish_job(job_id,attempt,failure_code) terminates the matching active attempt. Ambiguous database failures rely on lease expiry. Three claims maximum. SIGTERM stops between pages and leaves the durable position for reclaim. Inspect /ready for current state, /health for liveness and jobs.error_code for terminal errors. Logs contain counts and failure classes only. Never retry a bid submission here.
- Validate with a real development token before scheduling. Confirm the profile ID, nested employer/freelancer and project fields, money units, time zones, actual pagination links and access to competitors. Test a restart between pages. Compare two users and confirm no notification or submission side effects.

## Evidence and limits

Consulted the official Supabase guides for [email passwords](https://supabase.com/docs/guides/auth/passwords), [API keys](https://supabase.com/docs/guides/getting-started/api-keys), [REST](https://supabase.com/docs/guides/api/quickstart) and [functions](https://supabase.com/docs/guides/database/functions) through the Supabase GitHub documentation source. For Freelancehunt, cross-checked the legacy project client, the recorded Postman route inventory in data/priority_followup.json, [published bid example in a community SDK](https://github.com/dmytrohoi/freelancehunt-api/blob/master/freelancehunt/models/bid.py) and [community v2 response types](https://github.com/iliyalazarevwork-art/freelancehunt-mcp/blob/main/src/types.ts). These are secondary evidence. The [current provider collection](https://apidocs.freelancehunt.com/) and hosted database were inaccessible during implementation. The adapter and fixture tests do not establish live compatibility.

## Single-poller cutover, later approval only

1. Collect parity reports with manual shadow runs. Resolve missing IDs, permission differences and error rates. Test a durable notification outbox with a unique owner/project key and seed it with already-notified IDs before switching.
2. Prepare a bot release that keeps callbacks, editing, human approval and Mac submission intact while permitting its poll thread to be disabled independently. That release and notification bridge are future work.
3. During an approved window stop legacy polling first, verify it has stopped, then enable the new scheduler and one notification consumer. Check backlog, duplicate suppression and explicit approvals. Never automate submission.
4. For rollback disable Cron and the new notification consumer, stop the Worker, reconcile sent IDs and resume the single legacy poller. Keep stored records and the webhook intact.

## Container check

With BuildKit from the repository root, build and test without connecting the consumer to the network.

```sh
docker build -f worker/Dockerfile -t ninja-phase2-worker .
docker run --rm --network none ninja-phase2-worker python -m worker --once
docker run --rm --network none ninja-phase2-worker python -c 'import worker.durable'
```

For a trusted corporate TLS proxy, supply the approved CA bundle at build time with `--secret id=ca_bundle,src=/etc/ssl/certs/ca-certificates.crt` on Linux. It is mounted only for dependency installation. Keep TLS verification enabled. The default image command runs shadow mode and requires server variables.
