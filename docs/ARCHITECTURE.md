# Architecture

How Claro Engineer Network is put together, and why. [DESIGN_NOTE.md](DESIGN_NOTE.md) is the short version, and [SCALING.md](SCALING.md) describes what would change for 100,000 businesses.

## Overview

```
Browser ── HTTPS ──> Caddy ───────────┬─ /          Next.js: screens, Supabase Auth session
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
- Three endpoints work without signing in: the registration page, sending a registration, and the leaderboard. Each one is limited per address and minute. The counters live in the memory of the API process, which is enough for one server.

## Data model

| Group | Tables |
|---|---|
| Research | `acquisition_goals`, `research_runs`, `search_queries`, `source_documents` |
| Businesses | `businesses`, `business_locations`, `business_identifiers`, `research_run_businesses`, `duplicate_candidates` |
| Evidence | `business_evidence`, `verification_results`, `reviewer_notes` |
| Campaigns | `business_segments`, `business_segment_members`, `campaigns`, `campaign_messages`, `campaign_offers`, `budget_pools`, `approvals`, `campaign_invitations` |
| Workflow | `workflow_outbox` |
| Network | `registrations`, `leaderboard_points`, `campaign_events`, `learning_recommendations` |
| Operations | `agent_execution_logs`, `ai_evaluations`, `evaluation_conclusions`, `provider_pricing`, `users` |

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

## Sources

| Source | How it is used |
|---|---|
| TGREDCO supplier lists (2023 to 2026) | Official register. The PDFs are parsed without a model. Only rows in the two districts are kept |
| Pages found through Tavily search | Read directly, up to 3 pages for each site, then given to the model |
| Sites that refuse automated reading, such as Justdial | Never contacted. Only the search engine's summary is kept, and it can prove nothing on its own |

`config/publishers.yaml` lists the registers, directories, news sites, hosting services that many businesses share, and sites that are ignored, such as social networks.

**The fetcher** names itself, follows robots.txt, waits between requests to one site and stops at that site after a refusal. It connects only to public addresses, and checks this again after every redirect.

**The area** is Warangal and Hanamkonda. `config/geography.yaml` holds their towns and spellings, and the places that have moved to other districts. "Warangal Road" in another town does not count.

## Contact details

Contact details are removed in memory, before anything is stored, logged or sent to a model.

| Layer | State |
|---|---|
| `redact_document()` creates a `RedactedDocument`, the only type that storage and model calls will accept | Built |
| The execution log and container log redact every message | Built |
| A database trigger rejects phone numbers and email addresses in source, evidence, query, log and outbox tables | Built |
| The register parser drops the contact and address columns by position. The PDF is never saved | Built |

Invisible characters are removed first, because one inside a phone number would hide it from every pattern.

Patterns cannot catch every personal name in free text. No table that holds extracted business data has a field for a person.

## Research workflow

```
goal_parser → research_planner → ⏸ plan confirmation → web_search → source_extractor
→ structured_extraction → entity_resolution → verification_planner → evidence_verification
→ trust_scoring → business_segmentation → offer_planning → campaign_generation → offer_validator
→ ⏸ human approval ⇄ registration_activation → final_summary

learning_analysis: a workflow of its own, started from the analytics screen
```

**Waiting for people.** The workflow waits while any campaign is undecided. Each approval opens that campaign's registration page at once, then the workflow waits for the next decision. When all are decided, the last step writes a report with its limitations. Drafts with open problems do not hold up the run. If somebody decides on a campaign after its run has ended, a short workflow opens the page and renews the report.

**Resuming after an approval.** A crash between saving a decision and resuming the workflow must not lose either one:

1. The API writes the decision and a `workflow_outbox` row in one transaction.
2. The worker claims the row with `FOR UPDATE SKIP LOCKED` and resumes the workflow.
3. It marks the row done. A crash before this step means the event is delivered again.
4. After 8 failed attempts the row is marked `dead` and shown to an administrator.

Repeat delivery is harmless. The event is only a wake-up, and each step re-reads its state from the database.

**When a worker stops.** A worker holds a run by renewing a heartbeat. If the heartbeat is more than 60 seconds old, another worker takes the run and continues after the last finished step. A run that stops its worker more than five times is marked failed. A failed run can also be continued by hand from the same point.

**What the model decides.** It reads the goal and drafts search queries. Code then checks the result: a place outside the two districts stops the run, a place or number that is not in the goal text is ignored, and near-duplicate queries are dropped. An operator confirms or edits the plan before any search.

**Reading a page.** The model points at passages; code decides what they prove. A business is kept only if its name is on the page, a passage ties it to a place in the area, and the page connects it with solar work. Each passage must be on the page word for word. Text on a page that tries to instruct the model can therefore not add a business that the page does not name. Pages that never mention the area or solar work are not sent to the model. Public bodies that directories list next to firms, such as TGREDCO, are never recorded as a business.

**When something fails.** One unreadable page is recorded and skipped. If every search or every model call fails, the run stops with the reason and can be continued later. Finished searches, pages and readings are not repeated or paid for twice.

**Model calls.** Replies must match a schema, and only complete replies are used. An unusable reply gets one more try. Every call is logged with its tokens and cost, including failed ones, using the prices in `provider_pricing`.

**Spending limit.** A run stops before its next model call once model and search costs reach `CLARO_MAX_RUN_COST_USD` (default $1.00).

**Merging duplicates** needs two independent signals and no conflict.

| What two records share | Result |
|---|---|
| Registration number and a broadly similar name | Merged |
| Name and address, or name and own website | Merged |
| Only the name, only the website, or a number with a different name | A person decides |
| Similar in name, address or website, but with different numbers from one register | A person decides |

A name made only of common words, such as "Solar Energy Solutions", is not enough for a merge even with the same address or website. A merged record is kept and points to the surviving one. Because undecided pairs may be one business, the app reports how many businesses there are at least.

**Evidence** gets three separate judgments that are never averaged.

| Question | Decided from |
|---|---|
| Is the source authentic? | Who publishes the page and whether it was read directly |
| Does the text support the claim? | Whether the passage is on the page, says it clearly and is proven to be about this business. "Partial" passages are shown but earn no points |
| How old is the information? | A date the source itself states. The day we read it is never used |

**Known gap:** a site that copies a business's name and page titles looks like that business's own site. The evidence says when a web address does not carry the name, and a business with a second such website goes to a person.

## Checking and scoring

**Who is checked.** Two businesses for each partner the goal asks for, from 15 up to 40, because many turn out to have too little proof. They are taken in turn from each kind of firm and from both area groups. Four places are kept for firms that looked weak at first, so the results do not only cover firms that already look good. Records that may be the same business count once. The reason for each choice is stored.

**How one business is checked.**

1. One search for its name always runs. Results that do not name it are dropped.
2. Code reads the best page of up to three sites: its own website first, then news, then the rest.
3. The model gets these pages and a list of what is still missing. It may open more pages or search once more, within four calls. It can only open numbered results, never an address of its own.
4. It answers with passages. Code decides what each passage proves.

**Is it the same business?** Many local firms have similar names, so a matching name is not proof. A page counts only if it also shows the firm's registration number, its web address or its door number and PIN code, or if it is the firm's own site or the page it was found on. If only the name and the area match, the passage is shown as a possible match and earns nothing. If the area does not match either, it is dropped.

**Two scores, never combined.** Both add up to 100. The points are in `config/scoring.yaml`, and its version is stored with every result.

| Evidence trust: how well is it proven? | Points | Partnership fit: does it suit the goal? | Points |
|---|---|---|---|
| Identity | 20 | Solar services | 35 |
| Solar work | 25 | Area covered | 25 |
| Location | 15 | Installation and maintenance | 20 |
| How recent | 15 | Ready to work | 10 |
| Independent sources | 15 | Match with the goal | 10 |
| Signs of activity | 10 | | |

Independent sources are counted by publisher, not by page. The four TGREDCO lists are one publisher, and so is any site that repeats them. What a firm does is read from the quoted words without the firm's name: "Sunrise EPC Services" is a name, not a statement. Each line stores its reason, the evidence behind it, and whether a low value means "unknown" or "evidence against".

**Status,** first match wins:

| Status | When |
|---|---|
| Needs review | Something material does not add up, whatever the score |
| Insufficient evidence | Nothing proves who the business is or that it does solar work, or trust is below 55 |
| Verified | Trust is 75 or more, identity and installation work are well supported, and there is a readable official or own source and something dated within 3 years |
| Partially verified | Everything else |

These count as material: two registration numbers from one register, a number that the register gives to another firm, a second website, a source that says the firm has closed or was barred, and a look-alike record with a different number.

When a person joins two records or keeps them apart, the affected businesses are scored again from the stored evidence, without a new search. Reviewer notes are shown next to the result and never change it.

**Limits of the scores**

- The weights are a starting assumption. They have not been tuned against real outcomes.
- A low trust score means that little proof was found, not that the firm is bad.
- A listing on the official register that names installation work is enough for "Verified" on its own. It proves that the firm is registered and active, not how good its work is.

## Campaigns

**Groups follow from the evidence, not from a model.** Only verified and partially verified businesses can be addressed, and only if a source clearly places their office or their work in Warangal or Hanamkonda. Each one belongs to a single group, which depends on the solar work that its sources state.

| Group | What the sources state |
|---|---|
| Solar EPC companies | It designs and builds solar plants |
| Solar contractors and installers | It installs solar systems, but nothing says that it builds whole plants |
| Independent solar businesses | It is linked to solar work, without saying whether it installs |

No group is called "small" or "established", because no source proves how large a firm is. A group without businesses gets no campaign.

**Which offers a group gets.** One model call looks at all groups together and proposes a main offer and perhaps a second one for each, with a reason. Code then makes sure that no two groups get the same main offer or the same pair, and that every offer is switched on. A proposal that cannot be used is replaced by the usual offer of that group. The plan is stored with the run, so continuing after a failure does not change it. A draft with other offers than planned is not accepted. People may still change the offers by hand.

**What the model writes.** One call for each group produces the angle, the terms of the planned offers, a WhatsApp message and a follow-up in each language the goal asks for, and a text for the registration page. The model gets the goal, the offers with the reason for them, and figures about the group. It never sees a business name or text from a web page, so nothing on a page can influence a message. If its draft breaks a rule, it gets one more try with the list of faults, and the better draft is kept.

**What code checks**, in this order:

| Check | If it fails |
|---|---|
| Offers: known and switched on, ₹1,000 for each engineer in total, and within the free budget. Each campaign may use an equal share | The offers are not stored. The campaign stays a draft and shows why |
| Promises of income, projects, employment, contractual benefits or official backing, in English and Telugu | The campaign is stored with the problem and cannot be approved |
| Amounts in a message: only the exact amount of an offer that is paid in cash | Same |
| Form: one place for the registration link, no other address or contact detail, nothing left to fill in, right language, right length | Same |
| False urgency, such as "last chance", limited places or a deadline, in English and Telugu | Same |
| The standard sentence that joining guarantees no projects, income or employment. Code adds it | Same |
| How to stop the messages, in every message and follow-up. Code adds it | Same |

A campaign without problems then waits for approval. The model cannot approve one, and the database refuses to approve a campaign with open problems.

**Changes by people.** An operations manager can edit a campaign until it is decided. The same checks run on every save. Limits on money are never bent; a problem with the wording is saved and shown. If somebody else changed the campaign in the meantime, the second save is refused instead of overwriting the first. After approval, a trigger locks the texts and the offers.

`config/campaigns.yaml` holds the offers, their usual costs, whom each offer suits, the conditions, the groups and the standard sentences. "Faster payment" is switched off until Claro agrees to it as a real benefit.

**Limits of the campaigns**

- The offers and their usual costs are assumptions. Claro has to confirm them before the first approval.
- Whom an offer suits is an assumption until testers have answered. The reasons shown to the reviewer say so.
- The app sends nothing, so it cannot read a STOP either. The person who shared the message has to stop writing and record it as ignored.
- The checks for promises and urgency look for known phrases. An unusual wording can pass, so a person still has to read every message.
- The Telugu text has to be read by somebody who speaks Telugu. Code can check its script and known phrases, not its style.

## Approval

A reviewer or an administrator approves a campaign, rejects it or sends it back with a reason. The decision names the version that the reviewer saw, so a change made in the meantime is never approved unseen. All checks run again at that moment. One transaction then saves the decision, commits the budget and queues the event that opens the registration page. Decisions cannot be edited or deleted afterwards.

Nothing is sent. The operations manager copies the texts and the link and shares them.

**The link** contains a code derived from the campaign and a server secret. Only a hash of the code is stored, and it is kept out of the logs. A wrong code and a campaign that is not approved get the same answer.

## Registration and leaderboard

The registration page is in English and Telugu and works on a phone. It shows the approved invitation, the offers with their conditions and limits, the privacy notice and a separate consent, which is not ticked in advance.

- **Collected:** name, leaderboard name, business name, kind of member, district, experience and services. Unknown fields are refused, and so are phone numbers, email addresses and ID numbers inside a field.
- **Consent** is stored with the version of the notice. If the notice changes while somebody fills in the form, they have to agree again.
- **A form that is sent twice** creates one registration.
- **Points** come only from the server: 50 for joining, 30 for solar experience and 20 for two or more services. They rest on what the person states.

The public leaderboard shows the chosen name, district, state, points and offers, and nothing else. Full names and business names are visible only to operations managers and administrators.

**Closing a page.** An operations manager can close the registration page of an approved campaign and open it again. The approval and its budget stay as they are. Someone who asks to be removed can be deleted from the list of registrations, together with the points and the place on the leaderboard.

## Outcomes and learning

Outcomes come from people who agreed to test an invitation. An operations manager records whether tester T01 opened, joined or ignored it, and which offer mattered most. The app tracks nobody. Registrations are counted separately, because the app cannot know who else saw the link.

| Testers | Label on every rate and suggestion |
|---|---|
| Under 10 | Small sample, first impression only |
| 10 to 29 | Small sample, low confidence |
| 30 or more | Moderate confidence |

On request, one model call suggests what to try next. The model gets the figures and has to name the ones it relies on. It may not write any number itself: code copies the figures from the database and shows them next to the suggestion. A suggestion changes nothing on its own. A new analysis needs new outcomes, so the same data is not paid for twice.

**Limits of this part**

- The descriptions of the offers are in English on the Telugu page as well, because that is the text the reviewer approved.
- Nobody checks what a person states when registering. Offers therefore apply only after Claro has confirmed the registration, which happens outside the app.
- One person can register for two campaigns, and would then appear twice on the leaderboard.

## Retention

An administrator marks a finished run as reviewed. Thirty days later the worker deletes what the run collected. It looks for due runs when it starts and then every hour. Until that day the administrator can take the review back.

| Deleted | Kept |
|---|---|
| Sources, search queries, quotes, scores, duplicate decisions, workflow state | The goal, the plan, the figures and the closing report |
| Businesses that no other run found | Businesses that another run found, with the scores of that run |
| Registrations, their points and the outcomes that came from them | Campaign texts, offers, decisions and the committed budget |
| Contents of the evaluation cases and the notes on them | The answers, the report, the costs, and outcomes recorded for anonymous testers |

- **One transaction.** Either everything goes or nothing does. If one run cannot be deleted, the error is logged and the others continue.
- **The figures are saved first,** because they are normally counted from the rows that disappear.
- **Open registration pages close** on that day. Nothing new can be started from a run that is marked as reviewed.
- **The notice on the registration page** states the deletion. Its version is stored with each consent.

The assignment asks for deletion "30 days following review". This is one reading of it: the review of the whole run, not of each campaign. Backups of the hosted database are outside the app and follow the settings of Supabase.

## Evaluation

People check the AI's work, and the report contains only what they answered. Thirty cases are drawn from one finished run with a fixed seed, so nobody picks them by hand: 10 on reading businesses, 5 on duplicates, 5 on evidence, 5 on trust scores and 5 on campaign texts. Rare and weak results are included on purpose.

- **Blind where it matters.** For duplicates and trust scores, the AI's result stays hidden until the person has answered. After that the answer is final. The API does not send the hidden result, so it cannot be found in the browser either.
- **No default answers.** Nothing is selected in advance, and "I cannot judge this" needs a reason. Such a case counts neither as correct nor as wrong.
- **No early report.** The API refuses it until every case has an answer and a person has written down the worst mistake and what to do about it.
- **The cases are copies.** Later changes to a business do not change what was judged.

`config/evaluation.yaml` holds the sample and the limits for a campaign to count as correct. `python -m scripts.evaluation report RUN_ID --write` saves the report as `docs/EVAL_REPORT.md`.

**Limits of the evaluation**

- Thirty cases from one run give an indication, not a proof. The percentages are not weighted by how often each result occurs.
- It shows whether the businesses that were read are right, not which ones were overlooked.

## Deployment

`deploy/aws/claro.yaml` describes everything on AWS in a stack of its own, with its own network. [deploy/README.md](../deploy/README.md) explains each step.

| Part | How |
|---|---|
| Server | One EC2 instance (ARM64) with Docker Compose: Caddy, web, API, worker |
| HTTPS | Caddy gets and renews the certificate. Only ports 80 and 443 are open |
| Access for administrators | AWS Session Manager. There is no SSH port and no key |
| Secrets | Parameter Store, encrypted. The server can read only the values of this app |
| Images | Built on a developer's computer, stored in ECR, named after the git commit |
| Logs and alarms | CloudWatch keeps the container logs for 30 days. Alarms watch memory, disk and the server itself |

- **A release** stores the Compose file, the Caddyfile and the version in Parameter Store and tells the server to load them. The server does the same at every start, so a new server needs no work by hand.
- **Containers** cannot change their own files, have no extra rights and cannot reach the credentials of the server.
- **The API can be reached only through Caddy.** Caddy sets the visitor's address itself, so nobody can avoid the limit for each address with a made-up header.
- **Registration codes** do not appear in the logs. Caddy removes them before it writes an address, and the other parts do not log addresses.
- **Database connections.** The pooler of hosted Supabase allows 15 for each user. The API uses up to 6 and the worker up to 8.
- **The worker** touches a file every 15 seconds. Docker marks it as unhealthy when the file gets old.

**Limits of the deployment**

- One server. If it fails, the app is away for some minutes. No data is lost, because the data is at Supabase.
- During a release, pages can fail for some seconds.
- Nothing checks the public address from outside.

## Server size

Measured on 29 December 2026 with the ARM64 images from `deploy/docker-compose.yml`: one real research run of just under five minutes, while three clients kept reading the API, and then ten clients loading pages without pause. The figures are the highest memory that could not be given back.

| Container | Peak |
|---|---|
| Worker, while it reads the official registers | 409 MB |
| Web | 120 MB |
| API | 116 MB |
| **All together, if they peak at the same moment** | **645 MB** |

- Reading the registers four times in a row did not raise the worker's peak, and one worker handles one run at a time.
- About 500 MB more is allowed for the operating system, Docker, Caddy, and the CloudWatch and Session Manager agents. That part is an estimate and will be checked on the server.
- This adds up to about 1.15 GB, so a `t4g.small` with 2 GB is enough. The database runs at Supabase and needs no memory here.
- Under that load the API answered in 34 ms in the median and 133 ms in 95 of 100 cases.

Building the web image needs more memory than running it, so the images are built elsewhere and not on the server.

## Technology

| Choice | Reason |
|---|---|
| Claude Haiku 5.5 | Low cost for many small extraction calls. The model is a setting for each step |
| PostgreSQL for data, queue and checkpoints | One system to run, and one transaction can cover a decision and its event |
| pdfplumber rather than PyMuPDF | MIT licence; PyMuPDF is AGPL or commercial |
| No headless browser for research | The company sites tested return their content without JavaScript |
