# Claro Engineer Network

An internal tool that helps Claro Energy find, check and recruit solar installation partners in Warangal and Hanamkonda. An operations manager types a goal such as "Find 20 reliable solar installers near Warangal and get them to join us". The system researches public sources, scores each business from traceable evidence and drafts a WhatsApp campaign for each group of businesses. Nothing is activated until a person approves it, and no messages are ever sent.

## Status

| Phase | Scope | State |
|---|---|---|
| 0 | Database, login, roles, dashboard shell | Done |
| 1 | Goal to editable research plan, worker, logs, cost | Done |
| 2 | Discovery from public sources, duplicate handling | Done |
| 3 | Evidence checks and scoring | Done |
| 4 | Campaigns in English and Telugu, budget limits | Done |
| 5 | Approval, registration, leaderboard, learning | Done |
| 6 | Retention, evaluation, end-to-end tests | Done |
| 7 | AWS deployment and remaining documents | Live at https://claro.invokary.com, where the workflow has run up to a registration. [What is still open](docs/ACCEPTANCE.md#open) |

| Document | Contents |
|---|---|
| [docs/DESIGN_NOTE.md](docs/DESIGN_NOTE.md) | Problem, users, approach and decisions on three pages |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How each part works, and its limits |
| [docs/SCALING.md](docs/SCALING.md) | What would change for 100,000 businesses |
| [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) | Each of the 41 acceptance criteria with its state and evidence |
| [docs/VIDEO_SCRIPT.md](docs/VIDEO_SCRIPT.md) | Script of the walkthrough |
| [deploy/README.md](deploy/README.md) | Deployment on AWS, step by step |

The PDFs of the submission are in [submission/](submission/): the product and design note, and the AI report. `python3 submission/source/build.py` builds them again.

`docs/EVAL_REPORT.md` will follow when people have assessed all 30 cases.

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

Add `ANTHROPIC_API_KEY` and `TAVILY_API_KEY` to `.env`. Research needs them; login and the dashboard do not. A run for 20 partners finds businesses, checks 40 of them and writes a campaign for each group. Two full runs in December 2026 took about 5 minutes each. They cost $0.12 and $0.16 for the model and needed 75 and 65 searches, each of which costs one Tavily credit. The app counts a credit as $0.008, so a run without earlier search results counts as about $0.70. A run stops at $1.00: change `CLARO_MAX_RUN_COST_USD` to move that limit. Set `CLARO_SEARCH_CACHE_DIR` while developing to reuse earlier search results instead of paying for them again. Roles are `admin`, `operations_manager` and `reviewer`. There is no self sign-up.

After a campaign is approved, its page shows the registration link. The link starts with `CLARO_PUBLIC_BASE_URL`, and nobody needs an account to open it. The leaderboard is at `/network/leaderboard`.

### Evaluate a run

Open **Evaluations**, choose a finished run and draw its cases. People then answer them one by one. The report appears when all cases have an answer, and `python -m scripts.evaluation report RUN_ID --write` saves it to `docs/EVAL_REPORT.md`.

### Delete the data of a run

An administrator marks a finished run as reviewed at the bottom of its page. The worker deletes its data 30 days later. `CLARO_RETENTION_DAYS` changes the number of days. The registration notice in `backend/config/registration.yaml` and the dialog on the run page name 30 days too, so change them together.

## Checks

```bash
cd backend
.venv/bin/ruff check . && .venv/bin/mypy app scripts && .venv/bin/pytest -n 4

cd ../frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Backend tests need the local Supabase stack. Each test worker uses its own temporary database, so your local data is not touched. To check a finished run against its sources, use `python -m scripts.audit_run RUN_ID`: every quote must be in its source word for word, every business must be tied to the area, every point must rest on evidence proven to be about that business, every campaign must keep the limits and promise nothing, registration may be open only for campaigns that a person approved, and no contact details may be stored.

`tests/integration/test_end_to_end.py` tells the whole story in one test, from the goal to the deletion of its data. Everything outside the app is made up there. The tests in `tests/live` call Claude, Tavily and the official register for real. They are skipped unless you ask for them, and cost less than one US cent and one search credit:

```bash
CLARO_LIVE=1 .venv/bin/pytest tests/live
```

After changing an API response, run `python -m scripts.export_openapi` in `backend`, then `npm run types` in `frontend`.

## Layout

| Folder | Contents |
|---|---|
| `backend/app` | FastAPI routes, business rules, models, research workflow and worker |
| `backend/config` | Supported area, publishers, scoring rules, offers and campaign rules, registration texts and points |
| `backend/app/llm/prompts` | The instructions for the model, one file for each step |
| `backend/scripts` | Migrations, local and production settings, user creation, run audit, evaluation |
| `frontend/src` | Next.js screens; API types are generated |
| `supabase/migrations` | Schema, database-enforced rules, access control |
| `deploy` | Docker Compose, Caddy, the AWS template and the release script |
| `docs` | Design documents |
