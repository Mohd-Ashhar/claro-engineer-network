# Product and design note

Claro Engineer Network. December 2026.

## Business problem

Claro Energy needs local partners who install and maintain solar systems. Finding them today means manual searching, copied lists and phone calls, and nobody can say afterwards why one firm was trusted and another was not. Many local firms have almost the same name, some lists are outdated, and a wrong promise in an invitation can cost money or trust.

The product turns one sentence, "Find 20 reliable solar installers near Warangal and get them to join us", into a list of real businesses with proof, and into invitations that a person approves.

## Target users

| User | What they need |
|---|---|
| Operations manager | Enter a goal, check the plan, see who was found, prepare and share invitations |
| Reviewer | See exactly what would be offered and to whom, then approve, reject or send back |
| Administrator | Costs, logs, evaluation and deletion of data |
| Solar engineer or firm | A clear invitation in English or Telugu, and a short form that works on a phone |

## Product approach

1. **Proof before names.** Every business keeps its sources. Each line of a score names the quoted passages behind it and the page they came from.
2. **"We do not know" is a result.** The first run on the live site found 54 records, which are at least 45 different businesses. The target was 50. 40 were checked: 5 verified, 16 partially verified, 1 for review and 18 with insufficient evidence. The app reports these numbers as they are.
3. **Two scores that are never combined.** Evidence trust says how well a business is proven. Partnership fit says whether it suits the goal.
4. **A person decides twice.** An operator confirms the search plan, and a reviewer approves every campaign. The app sends nothing. People share the approved text and link themselves.

## Architecture

```
Browser ── HTTPS ──> Caddy ─┬─ /          Next.js: screens, Supabase sign-in
                            └─ /api/v1    FastAPI: permissions, rules, transactions
                                             │  decision and event in one transaction
        Supabase PostgreSQL  <───────────────┤
        data, event queue, workflow state <──┴── Worker: runs the LangGraph workflow
                                                  │
                          Claude Haiku 5.5, Tavily search, official register, public pages
```

It is one application with a separate worker, on one ARM64 server (AWS EC2, Docker Compose). Secrets are in AWS Parameter Store and logs in CloudWatch. PostgreSQL is also the queue, so an approval and the event that follows from it are saved together or not at all. If the worker stops, another one continues after the last finished step.

## AI design

Three agents run inside one controlled workflow, because each job needs other tools and other limits:

| Agent | May use | Must not |
|---|---|---|
| Scout: finds businesses | Search and page reading | Judge a business |
| Analyst: checks each one | Read-only search tools, four calls for each business | Set a score or a status |
| Campaign writer | No tools. It sees counts about a group, never a name or a page | Approve, send or choose an amount above the limit |

With one agent for everything, text on a web page could reach the messages, and one long conversation would be harder to test, repeat and pay for. The agents share no conversation. They pass on checked records in the database, so each can be changed and tested alone.

| The model does | Code or the database does |
|---|---|
| Reads the goal, suggests search queries | Restricts the area, removes repeated queries |
| Points at passages on a page | Checks that each passage is on the page word for word, and what it proves |
| Looks for more evidence, within four tool calls for each business | Calculates scores, status and duplicates |
| Proposes the offers for each group and writes WhatsApp messages | Gives no two groups the same main offer. Checks amounts, promises, false urgency, the opt-out and the language |
| Suggests what to try next | Copies all figures from the database |

- **Web pages are untrusted.** Contact details are removed before anything is stored or sent to the model. The model cannot open an address of its own, and text on a page cannot add a business that the page does not name.
- **Money rules are in the database.** ₹1,000 for each engineer and ₹50,000 in total hold even for direct SQL and for two approvals at the same moment.
- **Everything is recorded.** Each model call is stored with its tokens and cost. A full run costs $0.12 to $0.16 for the model and 65 to 75 search credits, and takes about five minutes. A run stops at $1.00. In the first live run, a verified lead cost $0.14 with searches at list price, of which $0.02 was for the model. Counting partially verified firms too, it was $0.03.
- **The final decision stays with a person.** The AI can recommend a campaign. It has no way to approve one.

## Prioritisation decisions

- **One complete path first:** goal, research, proof, campaign, approval, registration, learning. Extra features came after that.
- **One area done properly.** Warangal and Hanamkonda only, with their towns, spellings and changed district borders.
- **Official register first.** The supplier lists of TGREDCO are the strongest proof available. Websites and news add to them.
- **A small, cheap model** with strict checks around it, because most calls are short reading tasks. The model is a setting for each step.
- **Careful merging.** The same name or the same website alone never merges two records. A person decides these cases.

## Features excluded, and why

| Excluded | Reason |
|---|---|
| Sending WhatsApp messages or emails | Outreach needs consent and a person who takes responsibility |
| Reading Justdial or IndiaMART pages | They refuse automated reading. Only the search engine's summary is kept, and it proves nothing alone |
| Phone numbers and email addresses | Not needed to judge a firm, and personal data in many cases |
| Checking identity documents | The brief excludes them, and the risk is high |
| Payment of rewards | Claro confirms a registration first, outside the app |
| More districts, automatic follow-ups, several servers | Useful later. They would not make the first result better |

## Success metrics

| Question | Metric | Target for a pilot |
|---|---|---|
| Is the list right? | Share of checked results that people call correct | 90% for businesses, 85% for scores |
| Is it useful? | Verified and partially verified firms in each run | 20 or more |
| Is it cheaper? | Model and search cost for each verified lead | Under $0.25 |
| Do people join? | Registrations for each 100 shared invitations | Set after the first campaign |
| Is it safe? | Contact details stored, campaigns opened without approval, budget exceeded | Always 0 |

The targets are proposals. Accuracy will be measured by people on 30 cases, and the app shows no figure before they have finished.

## Scaling to 100,000 profiles

The main change is to stop treating each goal as new research. A goal would first search the businesses that are already known, and research would only fill gaps and renew old evidence.

- Several workers take small jobs from the queue: one page, one business or one comparison.
- Every source gets its own speed limit and its own date for the next visit.
- Evidence is kept as history and expires by type, so only outdated facts are checked again.
- Duplicate search compares likely candidates only, and people see the most valuable unclear cases first.
- Simple pages go to the small model and contradictions to a stronger one.

The canonical business records, evidence history and database queue in this version are the base for this. [SCALING.md](SCALING.md) has the details.
