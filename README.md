# Freelancehunt Ninja 2.0

Phase 1 adds a local dashboard and a dry-run worker alongside the existing Telegram application. No external account is needed. See [architecture, audit and Supabase runbook](docs/foundation.md).

## Local development

Use Node 24 and Python 3.13 (tested with 3.13.5). From the repository root run the following in separate terminals.

```sh
cd web
npm ci
npm run dev
```

Open the Vite address and navigate from Dashboard to Settings. Hash routes support reloads without server rewrites. Seven areas show future scope. Empty metrics represent missing data. Settings can probe Supabase Auth when configured. No session or live data sync yet.

```sh
python3.13 -m worker --once
python3.13 -m worker
```

Check `curl -fsS http://127.0.0.1:8090/health` for dry-run, at least one completion and zero failures. Python standard library only. Export optional settings in the shell. The worker does not load dotenv files.

## Checks

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r research/requirements.txt ruff==0.17.7
.venv/bin/ruff check worker tests
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m unittest discover -s research/tests
cd web
npm run lint
npm test
npm run build
```

Cloud setup uses uv to provision the same virtual environment. Vitest runs PostgreSQL locally with PGlite and minimal Auth and Storage fixtures. The legacy test mocks external calls. Running freelancehuntNinja.py directly changes webhook registration and sends Telegram messages. Keep it out of development startup.
