# Architecture

How Claro Engineer Network is put together, and why. Items marked **(planned)** are designed but not built yet.

## Overview

```
Browser ── HTTPS ──> Caddy (planned) ─┬─ /          Next.js: screens, Supabase Auth session
                                      └─ /api/v1    FastAPI: permissions, rules, transactions
                                                       │ writes data and outbox event together
                       Supabase PostgreSQL <───────────┤
                       data, outbox, checkpoints <─────┴── worker: runs LangGraph
                                                            external: Claude, Tavily, public web
```

Three choices shape everything else:

1. **Rules live in code and in the database, never in a prompt.** Scoring, merging, budgets and approvals do not depend on what a model says.
2. **The browser never reads tables.** It uses Supabase only to sign in. All data goes through the API.
3. **The worker is a separate process** from the API, so restarting the API cannot kill a research run.

## Sign-in and permissions

- Supabase Auth issues tokens signed with an asymmetric key. The API checks the signature, issuer, audience and expiry against the published public keys.
- The role comes from `public.users` on every request, not from the token, so removing access takes effect at once.
- Supabase Auth creates an account first and records its role in a second step. Triggers on both steps keep `public.users` in line. An account with no role has no access.
- Row-level security is on for every table and the browser roles have no grants. The API connects as `app_backend`, which cannot change users, pricing or the budget pool, and cannot edit or delete approvals.

## Data model

| Group | Tables |
|---|---|
| Research | `acquisition_goals`, `research_runs`, `search_queries`, `source_documents` |
| Businesses | `businesses`, `business_locations`, `business_identifiers`, `research_run_businesses`, `duplicate_candidates` |
| Evidence | `business_evidence`, `verification_results`, `reviewer_notes` |
| Campaigns | `business_segments`, `business_segment_members`, `campaigns`, `campaign_messages`, `campaign_offers`, `budget_pools`, `approvals`, `campaign_invitations` |
| Workflow | `workflow_outbox` |
| Network | `registrations`, `leaderboard_points`, `campaign_events`, `learning_recommendations` |
| Operations | `agent_execution_logs`, `ai_evaluations`, `provider_pricing`, `users` |

- **One business, many runs.** `businesses` holds one canonical record. `research_run_businesses` links it to each run that found it and says whether it is based in the area or only serves it.
- **Identifiers are unique per business, not globally.** Two unmerged records may share a registration number while a person reviews them.
- **GSTIN is not stored,** because it contains the owner's PAN.
- **Street addresses are not stored in structured fields.** `address_key` is a keyed hash, so two addresses can be compared without being readable.

## Money

The limits are enforced inside PostgreSQL, so no route, script or model output can skip them.

| Limit | How |
|---|---|
| ₹1,000 per engineer, all offers in a campaign combined | A trigger locks the campaign and sums every offer |
| ₹50,000 across all campaigns | A check on `budget_pools`, changed only through `commit_campaign_budget()` |
| Offer total equals reward × participants | A check on each offer |
| No offer change after approval | A trigger |

`commit_campaign_budget()` locks the campaign and then the pool, recalculates from the stored offers and raises an error if a limit would be broken. Tests cover two simultaneous approvals and direct SQL.

**Known gap:** the ₹1,000 limit applies per campaign. The system does not collect phone numbers or IDs, so it cannot tell when one person joins two campaigns.

## Contact details

Contact details are removed in memory, before anything is stored, logged or sent to a model.

| Layer | State |
|---|---|
| `redact_document()` creates a `RedactedDocument`, the only type that storage and model calls will accept | Redactor built; callers planned |
| The execution log and container log redact every message | Built |
| A database trigger rejects phone numbers and email addresses in source, evidence, query, log and outbox tables | Built |
| The register parser drops contact columns by position | Planned |

Patterns cannot catch every personal name in free text. No table that holds extracted business data has a field for a person.

## Research workflow

The first three steps are built. The rest are planned.

```
goal_parser → research_planner → ⏸ plan confirmation → web_search → source_extractor
→ structured_extraction → entity_resolution → verification_planner → evidence_verification
→ trust_scoring → business_segmentation → campaign_generation → offer_validator
→ ⏸ human approval → registration_activation → final_summary
```

**Resuming after an approval.** A crash between saving a decision and resuming the workflow must not lose either one:

1. The API writes the decision and a `workflow_outbox` row in one transaction.
2. The worker claims the row with `FOR UPDATE SKIP LOCKED` and resumes the workflow.
3. It marks the row done. A crash before this step means the event is delivered again.
4. After 8 failed attempts the row is marked `dead` and shown to an administrator.

Repeat delivery is harmless. The event is only a wake-up, and each step re-reads its state from the database.

**When a worker stops.** A worker holds a run by renewing a heartbeat. If the heartbeat is more than 60 seconds old, another worker takes the run and continues after the last finished step. A run that stops its worker more than five times is marked failed. A failed run can also be continued by hand from the same point.

**What the model decides.** It reads the goal and drafts search queries. Code then checks the result: a place outside the two districts stops the run, a place or number that is not in the goal text is ignored, and near-duplicate queries are dropped. An operator confirms or edits the plan before any search.

**Model calls.** Replies must match a schema, and only complete replies are used. An unusable reply gets one more try. Every call is logged with its tokens and cost, including failed ones, using the prices in `provider_pricing`.

**Spending limit.** A run stops before its next model call once model and search costs reach `CLARO_MAX_RUN_COST_USD` (default $0.50).

**Merging duplicates** needs two independent signals and no conflict. A shared domain or a similar name alone never merges two businesses; a person decides.

**Evidence** gets three separate judgments that are never averaged: is the source authentic, does the text support the claim, and how old is the information.

## Technology

| Choice | Reason |
|---|---|
| Claude Haiku 5.5 | Low cost for many small extraction calls. The model is a setting for each step |
| PostgreSQL for data, queue and checkpoints | One system to run, and one transaction can cover a decision and its event |
| pdfplumber rather than PyMuPDF | MIT licence; PyMuPDF is AGPL or commercial |
| No headless browser for research | The company sites tested return their content without JavaScript |
