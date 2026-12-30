# Product and design note

Claro Engineer Network. Live at https://claro.invokary.com (sign-in needed). 30 December 2026.

An operations manager types "Find 20 reliable solar installers near Warangal and get them to join us". The app comes back with real businesses, the proof for each one, and campaigns that wait for approval. In the run of 30 December it found 114 records (about 97 different businesses) and checked 40 in depth: 7 verified, 9 partially verified, 1 for review and 23 with not enough evidence. It did not fill the list up to 20 with weak names, because a short list that is right is worth more to Claro than a long one that is not.

## Users

| User | Problem today | What the app gives them |
|---|---|---|
| Operations manager (main user) | Searches by hand and cannot say later why a firm was trusted | One goal in plain words, a search plan to confirm, and a list with proof |
| Reviewer | Answers for the money and the promises made in Claro's name | The message, the offer, the cost and the reason on one screen, to edit, reject or approve |
| Engineer or small firm | Must decide quickly if an invitation is serious | A short WhatsApp message in English or Telugu, a way to stop it, and a form for the phone |

These needs come from the brief and my own reasoning. I have not interviewed users, so this would be my first step in a pilot.

## What I cut and why

I built one complete path first, from the goal to a tester who joins. Depth came second and extra features last.

| Cut | Why |
|---|---|
| All areas except Warangal and Hanamkonda | Place names, spellings and changed district borders need care. If the place is wrong, every later step is wrong |
| Sending messages | The brief does not need it. A person copies the approved text, so nothing goes out by mistake |
| Phone numbers and emails of firms | They are often personal data and prove nothing. They are removed before anything is stored. The price is that Claro looks up the contact through the source link |
| Reading Justdial and IndiaMART | They refuse automated reading. Only the search engine's summary is kept, and it cannot prove a firm on its own |
| GST check | The search needs a CAPTCHA, and the number contains the owner's PAN. So the app cannot say if a GST registration is active |
| Paying rewards, automatic follow-ups | Claro has to confirm a registration first. Both are useful only after the first real campaign |

## Success metrics

| Question | Metric | Target for a pilot | So far |
|---|---|---|---|
| Does it find enough partners? | Verified and partially verified firms in a run | 20 | 16 |
| Is it right? | Outputs that a person calls correct | 90% for businesses, 85% for scores | See AI report |
| Is it worth the cost? | Model and search cost for each verified lead | Under $0.25 | $0.10 |
| Do people join? | Sign-ups for each 100 shared invitations | Set after the first campaign | 2 test sign-ups |
| Is it safe? | Contact details stored, campaigns opened without approval, budget exceeded | Always 0 | 0 |

In the end one figure matters most: partners who join and complete a first job. The app cannot measure it yet, because job scheduling is outside this version.

## Architecture

![Architecture and workflow](architecture.svg)

- **One application with a separate worker.** This is enough for two districts and simple to run. A restart of the API does not stop a research run, and a new worker continues after the last finished step.
- **PostgreSQL is also the queue.** An approval and the event that follows from it are saved together or not at all.
- **The offer limits are in the database.** ₹1,000 for each engineer and ₹50,000 in total hold even for direct SQL and for two approvals at the same moment.

## AI design

I use three agents inside one fixed workflow, because each job needs other tools and other limits. With one agent for everything, text from a web page could reach the messages, and one long conversation would be harder to test and to repeat.

| Agent | Tools | What it must not do |
|---|---|---|
| Scout | Search, page and PDF reading | Judge a business |
| Analyst | Search and page reading, at most four calls for each business | Set a score or a status |
| Campaign writer | None. It sees facts about a group, never a name or a web page | Approve, send, or go above a limit |

- **The model points, code decides.** The model points at a passage. Code checks that the passage is on the page word for word, and then calculates the score.
- **Two scores that are never combined.** Evidence trust says how well a firm is proven: identity 20 points, solar work 25, location 15, age of the source 15, a second source 15, recent activity 10. Partnership fit says how well it suits the goal. "Verified" needs 75 trust points, proof of installation work, and an official or own source.
- **Web pages are data.** The model cannot open an address of its own, and a page cannot add points or give instructions.
- **Failures are normal.** In the last run 19 page requests failed. They were logged and the run went on.
- **Small model, strict checks.** Most calls are short reading tasks, so I chose Claude Haiku 5.5. A run takes about six minutes and costs $0.12 to $0.18 for the model plus 65 to 75 searches. It stops at $1.00. Every call is logged with its result and cost.
- **The app learns from real results only.** Outcomes such as opened, joined or ignored are recorded, and the AI suggests what to change in the next campaign. Without recorded outcomes, code refuses a suggestion.
- **Tested.** 785 automated tests cover the offer limits, the scoring, approvals and crashes, among others. A separate script checks each finished run against 15 rules, for example that every quote is in its source.

Each group of firms gets its own main offer, and the writer has to explain why it suits them. These are the three campaigns of the last run:

| Group | Main offer | Why it could work |
|---|---|---|
| 10 firms that install systems | Starter kit, ₹500 | They can use it on the next job |
| 2 firms that build whole plants | ₹400 for each engineer they recommend and Claro confirms | They probably know several engineers |
| 4 local firms with no proof of installation work | Training place, ₹500 | It closes the gap that the check found |

Code checks the amounts, promises, false urgency, the opt-out and the language before a person sees a campaign.

**Known limits.** The ₹1,000 limit counts for each campaign. The app collects no phone number or ID, so it cannot see if one person joins two campaigns. The points of the trust score are my starting values and are not yet tuned with real results.

## How it grows to 1,00,000 profiles

This part is a plan. If every goal checked everything again, one worker would need about 10 days for 1,00,000 profiles, with $300 to $450 for the model and about $1,300 to $1,500 for searches. Comparing every record with every other one would mean 5 billion pairs. So the main change is that **a goal first searches the businesses we already know, and research only fills gaps and renews old proof.**

| Stage | What changes |
|---|---|
| More districts and states | Known businesses first. Each state brings its own official list, such as MSEDCL for Maharashtra, and its own language |
| About 5,000 profiles | Small jobs instead of whole runs, several workers, one shared speed limit for each website, and duplicate search only inside small groups with a similar name, address or number |
| About 25,000 profiles | Proof gets an expiry date: each new official list, 6 months for a website, 3 months for activity. Page texts move to object storage. Simple pages are read in cheaper batches, contradictions go to a stronger model |
| 1,00,000 profiles | The number of workers follows the queue, and a read copy of the database serves the lists. People see the most valuable unclear cases first, plus a random sample to find hidden mistakes |

Some things stay the same at any size: every fact has a source, code sets scores and limits, and a person approves each campaign.
