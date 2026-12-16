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

# Read-only schema check: requires only FREELANCEHUNT_TOKEN, no Supabase keys.
# Prints field names, JSON types and counts only; never values, IDs or URLs.
.venv-worker/bin/python -m worker --inspect-api
```

## Pagination safety gate

The official [Freelancehunt API response contract](https://apidocs.freelancehunt.com/) says successful responses contain `data` and `links`; single resource objects contain `id`, `type` and `attributes`; `links.self` is required, while pagination links such as `next`, `last`, `prev` and `first` are optional. The adapter now requires explicit `type` values for top-level project/bid resources and nested project, freelancer and employer resources instead of silently supplying defaults. The adapter now treats a valid `links.self` with no `next` (including `next: null`) as the documented terminal-page signal. An empty terminal page is valid. An empty page that still promises `next` is invalid.

When `next` is present, it must be a printable URL/reference containing exactly one `page[number]` equal to the current page plus one. Only that number is used. The client rebuilds the request with the configured origin, collection and filter; it never forwards credentials to a returned URL. Missing/malformed `links.self`, malformed `next`, ambiguous page numbers and a missing promised continuation (HTTP 404) fail closed without saving that page or advancing its checkpoint. Earlier committed pages remain visible and may represent partial data.

This rule is based on the published response contract rather than an invented terminal convention. The authenticated smoke test confirmed sequential continuation for pages 1–3 of `/projects` and `/my/bids`, but did not reach the terminal page.

A one-shot redacted inspection ran on the existing primary Railway service on 2026-12-16. It read only `/my/profile` and page 1 of `/my/bids`; no values, IDs, URLs or response bodies were retained. The profile parsed successfully. The bids response contained 10 records; all 10 had the expected top-level bid and nested project/freelancer resource types. Seven parsed; three failed only because the previous UAH/RUB validator rejected their currency codes. The diagnostic did not retain those codes. The response exposed `links.self`, `links.next` and `links.last`; `next` was present as a string, but the inspection deliberately did not follow it, so final-page behavior remains unobserved live.

The product model now accepts the four platform currencies confirmed for this integration: UAH, USD, EUR and PLN. On the follow-up one-shot read of the same first page, the aggregate was UAH 7, USD 2, PLN 1 and EUR 0; all 10 records parsed and produced usable own-bid rows. This is one account's first page, not a platform-wide distribution. Amounts remain in their original currency; no conversion or cross-currency comparison is performed. The one-shot inspector reports aggregate counts of three-letter currency codes only, with malformed or missing values grouped into `<invalid-or-missing>`. It never emits amounts, bid text, IDs, URLs or response bodies. Any other currency remains rejected by the strict model but can be identified by its redacted code/count. Keep Cron and automatic monitoring off; the primary Railway service remains restored to its original `python freelancehuntNinja.py` start command and online.

## Manual sync and monitoring

Leave automatic monitoring off. In Settings save a small list of numeric skill IDs, e.g. 86. Empty means all projects. Use **Sync once** on the linked development user. This calls request_sync() with no tenant input. One outstanding run and a minimum 60-second request gap are enforced by PostgreSQL. Check job status, processed rows, skipped items and completion time. Processed counts page mutations, including repeated project details. It is not a unique record count. The skipped counter is aggregate: it also includes unavailable project details and incomplete bidder identities, so it is not a standalone competitor-coverage metric. The Settings status explicitly warns that inaccessible non-owned project-bid pages do not mean zero bids. Compare stored external IDs, skill selection, own bid identity, timestamps, budget and visible competitor bids with the existing bot for the same window. Repeat the run and verify unique records and unchanged bid history.

Monitoring defaults to disabled. Preferences use RLS and require a minimum 60-second interval. Only after separate approval in an isolated development project enable Supabase Cron (pg_cron) and register the following **once** as administrator. Never schedule this against the live bot's production feed during shadow testing.

```sql
select cron.schedule('ninja-development-polls','* * * *','select public.schedule_polls()');
```

Enable monitoring only for the intended test account. Cron checks elapsed time from the last request each minute. Existing runs keep their category snapshot. Turning monitoring off stops scheduled processing at the next page boundary. To stop scheduling, disable monitoring and run `select cron.unschedule('ninja-development-polls')` if registered. Revoke manual access by setting manual_allowed=false. Stop the consumer before unlinking an account.

## Synchronization contract

- Read-only GET /my/profile, /my/bids, /projects, /projects/{id} and /projects/{id}/bids under v2. Use filter[skill_id] for category selection and page[number] for traversal. Only a sequential number from links.next is used. Never forward credentials to pagination URLs. Connect/read timeouts are 5/20 seconds. Pace calls and try at most three times on network failures, 408, 429 or 5xx. Long Retry-After values defer the job, with a one-hour cap.
- Own bids come from /my/bids. Match project bidders by freelancer ID against the verified account. Skip unidentified bidders and count missing details or initial project-bid pages (404). Treat 403 as a permanent permission error. Visibility depends on provider permissions. Own bid history can reference projects outside monitored categories. Competitor coverage is limited to visible bids on listed projects. Missing records never imply deletion.
- The Worker calls PostgREST /rest/v1/rpc/claim_job with an empty object. Each save_page call atomically upserts one page by owner and external ID, renews the five-minute lease and stores the next phase, page, category index and pending IDs in jobs.payload.cursor. The database rejects wrong identities, expired writes and stale attempts. Bid changes retain previous values. Partial responses preserve known non-null data. New projects arriving during numbered pagination can shift page boundaries. Subsequent scans reconcile by ID.
- retry_poll defers transient errors. finish_job(job_id,attempt,failure_code) terminates the matching active attempt. Ambiguous database failures rely on lease expiry. Three claims maximum. SIGTERM stops between pages and leaves the durable position for reclaim. Inspect /ready for current state, /health for liveness and jobs.error_code for terminal errors. Logs contain counts and failure classes only. Never retry a bid submission here.
- Validate with a real development token before scheduling. Confirm the profile ID, nested employer/freelancer and project fields, money units, time zones, actual pagination links and access to competitors. Test a restart between pages. Compare two users and confirm no notification or submission side effects.

## Evidence and limits

Consulted the official Supabase guides for [email passwords](https://supabase.com/docs/guides/auth/passwords), [API keys](https://supabase.com/docs/guides/getting-started/api-keys), [REST](https://supabase.com/docs/guides/api/quickstart) and [functions](https://supabase.com/docs/guides/database/functions) through the Supabase GitHub documentation source. For Freelancehunt, cross-checked the legacy project client, the recorded Postman route inventory in data/priority_followup.json, [published bid example in a community SDK](https://github.com/dmytrohoi/freelancehunt-api/blob/master/freelancehunt/models/bid.py) and [community v2 response types](https://github.com/iliyalazarevwork-art/freelancehunt-mcp/blob/main/src/types.ts). These are secondary evidence. The provider reference is now readable and was used for response-envelope, pagination and currency rules; authenticated payload shapes remain only partially verified. The adapter and fixture tests do not establish live compatibility.

## Recovery and operations

The queue still uses claim_job, save_page, retry_poll and finish_job. No migration is required for these fixes. Run offline by default and keep Cron disabled.

| Observation | Decision |
|---|---|
| Freelancehunt GET or database GET times out, fails to connect, or gets 408/429/5xx | Reads have no write effects. Try at most three HTTP requests with 1 s then 2 s backoff. Honor the larger Retry-After in seconds or HTTP-date form, capped at one hour. Defer immediately when the delay exceeds 15 s. |
| Database RPC gets an explicit HTTP 429 or a requests ConnectTimeout | Treat as rejected before execution or no connection established. Same bounded delays. No automatic HTTP redirect following. |
| Transient read or rejected page write exhausts short retries | Requeue the original lease with retry_poll. Wait at least 10 s after claim 1 or 100 s after claim 2, respecting longer provider delays. On claim 3 finish with retry_exhausted. |
| RPC has a read timeout, disconnect, 408, gateway/server 5xx, unreadable or unexpected success response | Log write_unconfirmed. A proxy failure can hide a commit. Do not repeat the mutation or issue a competing finish. Let PostgreSQL determine ownership. |
| Database rejects a request with a confirmed client error | Record database_credentials, database_permission, database_schema (recognized missing relation, column or function codes), or database_error. A malformed read yields database_response. |
| Provider rejects the account or payload | Fail with provider_credentials for 401, provider_permission for 403, provider_endpoint for a missing required endpoint or invalid_response for incompatible data. A 404 on a detail or initial project-bid page counts as skipped. A missing continuation fails the job. A 403 on a competitor page fails the run even if earlier pages were saved. |
| Wrong account, revoked manual access or disabled scheduled monitoring | Fail with access_denied. Unknown job layout can yield invalid_job. No submission or notification is attempted. |

An acknowledged save_page commits data and cursor together. Replaying an acknowledged page could double counters even if business rows deduplicate. A lost response therefore ends that processing cycle. An active five-minute lease prevents another claim. On expiry, the next attempt resumes from the persisted cursor, including after restart. If the page rolled back, the prior cursor remains. A lost claim may already own a job. A lost retry or finish may already have changed its status. Never force an unlock or start a duplicate job. A stale attempt receives lease_lost. Expiry after the third claim is terminal (lease_expired).

For a known lease, permanent failures go through finish_job with a fixed code. If credentials prevent claim or finish, the queue is unavailable, or even the retry RPC cannot be reached, the Worker cannot promise a recorded transition. Check the actual jobs row before acting. Missing server configuration exits with configuration_error before claiming. No job can be marked failed without a valid lease.

Check /health for liveness, last cycle, last_error, deferred and failed cycle counters. /ready responds 503 on an unsuccessful cycle. A later idle cycle restores readiness but keeps the last error until successful completion or process restart. Use jobs.status, attempts, lease_until and error_code as the durable record. Logs identify the phase, attempt or RPC without request bodies or credentials. For permanent errors, pause scheduling, confirm server configuration, profile ownership, permissions and applied schema in the intended environment. Resolve the underlying cause before requesting a single new manual run. Never paste credentials or provider payloads into issue reports.

## Freelancehunt evidence and validation gate

Evidence has different scopes.

- [Freelancehunt's official coding exercise](https://github.com/freelancehunt/code-test/blob/396a5e332268a0e3282d764065b776f22dc32bfe/README.md) shows GET /v2/projects with Bearer authentication. It mentions rate limits and invalid keys without specifying exact quotas.
- [Archived probe output](../data/priority_followup.json) and [probe code](../research/probes/priority_followup.py) record a 200 response with six projects for skill 86 and page 1, numeric UAH amounts, absent budget values and offset timestamps. The archived Postman inventory lists GET /v2/my/bids and GET /v2/projects/{project_id}/bids. Route existence does not grant project-bid visibility.
- The legacy script reads data[].attributes for lists, data.attributes for a single project and budget.amount/currency. This establishes the existing integration's expectations. No legacy code or credentials were used to send requests.
- [Project](https://github.com/dmytrohoi/freelancehunt-api/blob/b3a8567c6db11edd290221e6e360f978799c1317/freelancehunt/models/project.py) and [bid](https://github.com/dmytrohoi/freelancehunt-api/blob/b3a8567c6db11edd290221e6e360f978799c1317/freelancehunt/models/bid.py) examples in a community SDK informed [sanitized fixtures](../tests/fixtures/freelancehunt.json). They are reduced examples with substituted identities and content. They are not captured live responses.

A read-only authenticated smoke test was run on the existing primary Railway bot service on 2026-12-16. `GET /v2/projects` and `GET /v2/my/bids` both returned HTTP 200. Each first page contained 10 items; following the returned `links.next` reference produced HTTP 200 for pages 2 and 3 in both collections. The test followed at most two next links per collection and did not reach a terminal page. The Worker now uses the published optional-`next` contract to recognize a terminal response, but that terminal envelope has not yet been observed live for this account. `GET /v2/projects/{id}/bids` returned HTTP 404 for a project selected from the public projects feed. This proves that the current token can read its project feed and own bids, but did not expose competitor bids for that sampled non-owned project. The official docs list the route, while an independent September 2026 measurement also reports 404 for non-owned projects with regular freelancer tokens. Treat this as unavailable competitor coverage, never as an empty bid list. The current adapter counts a 404 on the initial project-bid page as skipped and does not create competitor rows; a 404 on a promised continuation remains a failure. No response bodies, credentials, bidder identities or project content were retained in the diagnostic logs. The smoke test used GET requests only and did not alter Freelancehunt data. It did not inspect `/my/profile` or nested response structures. **Before enabling shadow consumption**, use an authorized development account and a read-only API client with logging of request headers and response bodies disabled. Check each remaining unverified assumption below. Keep only sanitized field names, types and counts. Stop on a mismatch and update fixtures before proceeding.

1. GET /my/profile must identify the token's freelancer by numeric data.id. Check the optional type, scope and account ownership against the intended binding.
2. Compare /projects with and without filter[skill_id] to /projects/{id}. Verify current envelopes, positive integer IDs, name, description, publication time, nested employer.id/login, and missing or null budgets. Confirm that skill filtering is actually honored.
3. Check /my/bids for account scope, nested project.id/name, optional freelancer.id, status, winner flag, days, comment, timestamps and availability of historical bids. Missing project references are skipped. A conflicting freelancer ID is rejected.
4. Check /projects/{id}/bids only where authorized. Verify own versus competing identities, hidden bidders, login availability and 403/404 semantics. Unidentified project bidders are skipped. Do not infer zero competition from a missing or inaccessible page.
5. Compare displayed project and bid prices with the corresponding attributes.budget objects. The adapter keeps the numeric amount as provided with no unit conversion. It never copies the nested project's budget into the bid price. The adapter accepts the four platform currencies confirmed for this integration: UAH, USD, EUR and PLN. Amounts are stored with their original currency and are never converted or compared across currencies. Other currency codes fail strict validation and are surfaced only through redacted aggregate diagnostics. Verify units, precision, fees and hidden prices before relying on monetary analytics.
6. Verify /my/bids, /projects and /projects/{id}/bids separately. Capture sanitized first, intermediate, final and empty responses, including links.self and the presence/absence/null value of links.next. Compare final/empty behavior with the published optional-pagination-link contract and known totals. Record endpoint, date, filter, requested page, result count and exact pagination metadata with secrets removed. Add provenance-backed fixtures for any observed deviation before changing the adapter.
7. Review provider guidance for quotas, Retry-After and actual error statuses without intentionally exhausting limits. Verify the permitted request rate before any manual run. Keep scheduled production monitoring off.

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
