# Acceptance check

37 of the 41 criteria are met, 2 are partly met and 2 are not met. The open four need people: an evaluation, real testers, a video and a decision about who may see the repository.

Checked on 30 December 2026 against three things:

- **Live run:** the run of 29 December 2026 on https://claro.invokary.com, read from the production database. All 15 checks of `scripts.audit_run` passed on it.
- **Tests:** 507 unit tests, 198 integration tests and 80 tests of the web app passed. Everything outside the app is made up in them.
- **Server:** its settings, alarms and 3,090 log entries on AWS, and requests to the public address without a sign-in.

"Tests only" means that the function is built and tested but has not been used with real data yet.

"Second live run" means the run of 30 December 2026. It used the changes made that day: the opt-out, the official list of 2026, WhatsApp messages, another main offer for each group, the check for false urgency and the cost of a verified lead. It found 114 records and checked 40: 7 verified, 9 partially verified, 1 for review and 23 with insufficient evidence. All 15 checks passed on it too. The numbers below are from the first run unless they say otherwise.

## Open

| Criterion | State | What is missing |
|---|---|---|
| At least 25 AI outputs are manually evaluated | **Not met** | 30 cases are drawn from the second live run. Nobody has answered one yet, so there is no accuracy figure |
| Private repository is complete | **Not met** | The code is complete, but GitHub shows the repository to everyone. No password or key is in its files or its history |
| Learning recommendations use actual outcomes | **Partly met** | It works in tests, and code refuses a recommendation without recorded outcomes. Two test sign-ups exist, but no other outcome is recorded and no recommendation was made |
| Documentation and walkthrough are ready | **Partly met** | The video is recorded and the design note is ready. The AI report waits for the hand check |

## Original criteria

| # | Criterion | State | Evidence |
|---|---|---|---|
| 1 | Authenticated dashboard works | Met | Used on the live site. Without a sign-in, the dashboard leads to the login page and the API answers 401 |
| 2 | New acquisition goal can be entered | Met | Live run |
| 3 | AI generates a research plan | Met | Live run: 16 searches, confirmed by a person before anything was searched |
| 4 | At least two public sources are integrated | Met | Live run: 3 lists of the TGREDCO register, 50 company website pages, directories and news |
| 5 | Real business records are extracted | Met | Live run: 54 records, 0 without evidence |
| 6 | 50 real businesses are targeted without fabrication | Met | The target was 50. The live run found 54 records, which are at least 45 different firms, and the app reports it that way |
| 7 | Duplicate businesses are merged | Met | Live run: 2 merged, 11 pairs with only the same name left for a person |
| 8 | Every business has traceable source references | Met | Live run: 327 pieces of evidence, each word for word in its source |
| 9 | At least 15 businesses receive deep verification | Met | Live run: 40 |
| 10 | Trust scores have explanations | Met | Live run: every score has its parts and a reason |
| 11 | Partnership fit scores are separate | Met | Two scores with their own parts, never combined. `test_scoring.py` |
| 12 | Insufficient evidence is supported | Met | Live run: 18 of 40 |
| 13 | At least two campaign segments are generated | Met | Live run: 3 |
| 14 | English and Telugu messages are available | Met | Live run: 3 campaigns in both languages. A Telugu reader has not checked them yet |
| 15 | Offer limits are enforced programmatically | Met | Database rules. Live run: all offers within ₹1,000 and ₹50,000 |
| 16 | Human approval is mandatory | Met | Live run: 1 campaign approved by a person, 2 still waiting and without a registration page |
| 17 | Campaign editing and rejection work | Met | Editing: live run, one campaign is at version 3. Rejection: tests only |
| 18 | Approved campaign registration works | Met | One registration was made and then deleted on the live site |
| 19 | Consent is captured | Met | The database refuses a registration without consent. `test_registration.py` |
| 20 | Leaderboard is privacy-safe | Met | It shows the chosen name, district, state, points and offers. `test_registration.py` |
| 21 | Tester outcomes can be recorded | Met | Tests only. `test_analytics.py` |
| 22 | Learning recommendations use actual outcomes | **Partly met** | See above |
| 23 | Execution logs are available | Met | Live run: 481 entries from 15 steps |
| 24 | AI costs are tracked | Met | Live run: $0.12 for Claude and $0.60 for searches at list price |
| 25 | Failure recovery is implemented | Met | Live run: 29 pages failed and the run continued. Crashes at several points: `test_goal_to_plan.py`, `test_discovery.py`, `test_verification.py` |
| 26 | Prompt injection protections exist | Met | `test_instructions_on_a_page_cannot_buy_points`, and a test with the real model |
| 27 | Financial validation tests pass | Met | `test_database_rules.py`, including approvals and offers at the same moment |
| 28 | At least 25 AI outputs are manually evaluated | **Not met** | See above |
| 29 | Data retention is implemented | Met | Tests only, because no run is due yet. `test_retention.py` |
| 30 | Application is deployed | Met | https://claro.invokary.com, with a valid certificate |
| 31 | Private repository is complete | **Not met** | See above |
| 32 | Documentation and walkthrough are ready | **Partly met** | See above |

## Criteria added in the plan

| # | Criterion | State | Evidence |
|---|---|---|---|
| N1 | A business can hold several locations and identifiers and appear in several runs without duplication | Met | Live run: 4 businesses with several locations, 2 with several identifiers. Several runs: tests only, `test_one_business_in_two_runs_is_stored_once` |
| N2 | No phone number or email from a source in any table, checkpoint or log | Met | Live run: the audit and a search of all 3,090 server log entries found none. Checkpoints: `test_no_contact_details_are_stored_anywhere` |
| N3 | Matches on the domain or the name alone are never merged automatically | Met | Live run: all 11 pairs with only the same name were left for a person. `test_merge_table` |
| N4 | Both money limits hold for simultaneous requests and direct SQL | Met | `test_simultaneous_offers_cannot_pass_the_combined_limit`, `test_simultaneous_approvals_cannot_overspend`, `test_limits_bind_direct_sql` |
| N5 | Every stored business has evidence of being in or serving the two districts | Met | Live run: 31 based there, 23 serving them, 0 without |
| N6 | A crash after approval still leads to exactly one activation | Met | `test_a_worker_that_dies_during_activation_changes_nothing`, `test_the_same_event_twice_opens_one_page` |
| N7 | Every piece of evidence shows authenticity, grounding and freshness separately | Met | Live run: all three are set on all 327 |
| N8 | Runs on ARM64 EC2 with SSM secrets, CloudWatch logs and alarms | Met | One `t4g.small`, 4 encrypted settings, logs kept for 30 days, 3 alarms, all in the state OK |
| N9 | No existing project, stack or instance was changed | Met | All work happened in the `claro` stack, a separate Supabase project and one new DNS record |

## Points of the assignment that the lists above do not name

| Requirement | State | Evidence |
|---|---|---|
| Messages for WhatsApp, with a follow-up | Met | Second live run, 3 campaigns in English and Telugu. Short messages without a subject, at most 900 characters. `campaign_writer.md`, `check_message` |
| No false claims, fake urgency or promised income | Met | Second live run: the audit found none. `test_promises_are_found`, `test_false_urgency_is_found`, in English and Telugu |
| A way to opt out | Met | Second live run: in every message and follow-up. Code adds it to every message and follow-up, and a campaign without it cannot be submitted. `test_a_complete_message_passes` |
| Each segment has its own angle and offer, with a reason why it suits them | Met | Second live run: starter kit, referral bonus and training. `test_no_two_groups_get_the_same_main_offer`. The reason is under **AI rationale** |
| Real, current data | Met | The official list of 2026 names 50 firms in the two districts, the list of 2025 names 23 |
| Cost for each verified lead | Met | $0.14 in the live run: $0.12 for the model and $0.60 for searches at list price, for 5 verified firms. $0.10 in the second live run: $0.18 and $0.52 for 7 firms. Shown in the evaluation report |
| One agent or several, and why | Met | [Design note](DESIGN_NOTE.md#ai-design) |
| Campaigns go only to yourself and 2 to 4 people who agree | Open | The app sends nothing itself. Two test sign-ups so far |
| Never call a firm a fraud | Met | The app has four states: verified, partially verified, needs review and insufficient evidence |
| Delete the data 30 days after the review | Met | Tests only, `test_retention.py`. Somebody has to press **Mark as reviewed** |
