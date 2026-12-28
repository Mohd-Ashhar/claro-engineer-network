# Claro Engineer Network

An internal tool that helps Claro Energy find, check and recruit solar installation partners in Warangal and Hanamkonda. An operations manager types a goal such as "Find 20 reliable solar installers near Warangal and get them to join us". The system researches public sources, scores each business from traceable evidence and drafts recruitment campaigns. Nothing is activated until a person approves it, and no messages are ever sent.

## Status

| Phase | Scope | State |
|---|---|---|
| 0 | Database, login, roles, dashboard shell | Done |
| 1 | Goal to editable research plan, worker, logs, cost | Done |
| 2 | Discovery from public sources, duplicate handling | Done |
| 3 | Evidence checks and scoring | Done |
| 4 | Campaigns in English and Telugu, budget limits | Database limits done, rest planned |
| 5 | Approval, registration, leaderboard, learning | Planned |
| 6 | Retention, evaluation, end-to-end tests | Planned |
| 7 | AWS deployment and remaining documents | Planned |

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains the design and marks what is not built yet.

## Run it locally

You need Docker, the Supabase CLI, [uv](https://docs.astral.sh/uv/) and Node.js 26.

```bash
cd backend && uv sync
.venv/bin/python -m scripts.gen_local_signing_key
supabase start --workdir ..

.venv/bin/python -m scripts.dev_env        # writes .env and frontend/.env.local
.venv/bin/python -m scripts.migrate        # creates the tables
.venv/bin/python -m scripts.create_user you@example.com admin "Your Name"
.venv/bin/uvicorn app.main:app --port 8155 --reload
```

In two more terminals:

```bash
cd backend && .venv/bin/python -m app.worker   # runs the research
cd frontend && npm ci && npm run dev           # http://localhost:3100
```

Add `ANTHROPIC_API_KEY` and `TAVILY_API_KEY` to `.env`. Research needs them; login and the dashboard do not. A full run finds businesses and checks 20 of them. It makes about 80 model calls ($0.10 at the time of writing) and uses one Tavily credit for each search, about 35 to 40 in all. Set `CLARO_SEARCH_CACHE_DIR` while developing to reuse earlier search results instead of paying for them again. Roles are `admin`, `operations_manager` and `reviewer`. There is no self sign-up.

## Checks

```bash
cd backend
.venv/bin/ruff check . && .venv/bin/mypy app scripts && .venv/bin/pytest -n 4

cd ../frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Backend tests need the local Supabase stack. Each test worker uses its own temporary database, so your local data is not touched. To check a finished run against its sources, use `python -m scripts.audit_run RUN_ID`: every quote must be in its source word for word, every business must be tied to the area, every point must rest on evidence proven to be about that business, and no contact details may be stored.

After changing an API response, run `python -m scripts.export_openapi` in `backend`, then `npm run types` in `frontend`.

## Layout

| Folder | Contents |
|---|---|
| `backend/app` | FastAPI routes, business rules, models, research workflow and worker |
| `backend/config` | Supported area, publishers and scoring rules; later also offer rules |
| `backend/scripts` | Migrations, local setup, user creation, run audit |
| `frontend/src` | Next.js screens; API types are generated |
| `supabase/migrations` | Schema, database-enforced rules, access control |
| `deploy` | Docker Compose |
| `docs` | Design documents |
