# Freelancehunt Ninja 2.0

Phase 2 adds a private Supabase workspace and a read-only shadow consumer. The existing Telegram bot still owns notifications and human-approved Mac submission. Never start the live bot for local checks. It replaces the Telegram webhook.

- [Phase 2 setup, database preflight, API contracts and cutover](docs/phase-2.md)
- [Phase 1 audit and historical design](docs/foundation.md)

## Web

Node 24, Vite, React and TypeScript. Supply only the development URL and publishable key in web/.env.local using web/.env.example. Configure Supabase Auth redirects and apply the migrations in an approved development database first. With no configuration the app displays setup guidance.

```sh
cd web
npm ci
npm run dev
```

Register and confirm the email. Sign in to see Dashboard, Projects, My Bids, Competitors and Settings. The other four routes remain on the roadmap. Saving preferences does not install a scheduler.

## Worker

From the root with Python 3.13, run `python -m worker --once` for an offline check or `python -m worker` for dry-run health on port 8090. Only `--shadow` uses the durable queue and real services. Install worker/requirements.txt in a separate environment for that mode. See the runbook before connecting it.

## Offline tests

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r research/requirements.txt pydantic==2.14.4 ruff==0.17.7
.venv/bin/ruff check worker tests
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m unittest discover -s research/tests
cd web
npm ci
npm run lint
npm test
npm run build
```

The legacy test environment keeps its requests pin. Run the sync tests against the isolated Worker requirements with `python -m unittest discover -s tests -p test_sync.py`. Vitest uses mock Auth and local PGlite with fixture roles. Hosted validation is a separate step.
