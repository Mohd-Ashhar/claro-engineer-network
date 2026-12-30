# Scaling to 100,000 business profiles

This is a plan. None of it is built yet. The current version runs one worker on one server for two districts. It should stay that way until the numbers below say otherwise.

## Where the current version ends

| Part | Today, measured on real runs | At 100,000 profiles |
|---|---|---|
| Research | About 5 minutes for 65 businesses and 40 checks, one run at a time | About 9 days without pause for one worker, if every profile is checked once |
| Cost | $0.12 to $0.16 for the model and 65 to 75 search credits for 40 checked firms | $300 to $400 for the model for one full pass, plus 160,000 to 190,000 searches for $1,300 to $1,500 |
| Comparing records | Each new record with every known one | About 5 billion pairs, which is too many |
| Stored pages | 13 MB for six runs | About 6 GB for each full pass |

The figures on the right simply multiply today's figures. They only show the order of magnitude, but the conclusion is clear: **checking everything again for each goal does not work.** The canonical record of a business and its evidence history have to become the centre, and a goal becomes a search in them.

## What changes

### 1. A goal searches known businesses first

A goal is translated into conditions such as area, kind of work, status and age of the evidence. Known businesses that match are used at once. Research starts only for areas with too few matches or evidence that is too old. `businesses`, `business_locations` and `business_evidence` already exist independently of a run, and `research_run_businesses` already links one business to many runs.

### 2. Work in small jobs, taken by many workers

Today one worker holds a whole run. The run would be split into jobs: search one query, read one page, check one business, compare one group of candidates.

- The queue stays in PostgreSQL (`FOR UPDATE SKIP LOCKED`), which handles hundreds of jobs a second. Amazon SQS becomes worthwhile when workers run in several places.
- Each kind of job gets its own pool, so slow websites cannot block model calls.
- Every job can be repeated without harm, as the workflow steps can today.
- Workers move from one EC2 instance to a group that grows with the length of the queue.

### 3. Fetching pages from many workers, still politely

Several workers must not visit one site at the same time. The waiting time for each site, its robots.txt and a refusal move from the memory of one process to a shared store such as Redis. A site that refuses stays blocked for everyone. More workers mean more sites at once, never more requests to one site.

### 4. Discovery that looks for changes

- **Registers:** store a checksum of each list and process only new, changed and missing rows. A firm that disappears from a list is a finding of its own.
- **Websites:** ask whether a page has changed (`ETag`, `Last-Modified`, checksum) before reading it with a model.
- **Search:** plan queries by area and service, and stop repeating the ones that bring nothing new.

### 5. Evidence with an expiry date

| Evidence | Check again after |
|---|---|
| Registration on an official list | Each new list |
| Services and area on the firm's own site | 6 months |
| Signs of activity | 3 months |
| A report that a firm has closed or was barred | At once, then a person decides |

Old evidence is kept and marked as replaced, so a score can always be explained as of a certain day. A firm is checked again when something expires or when a goal needs it.

### 6. Finding duplicates among many

1. Put records into small groups that share a registration number, website, address key or similar name within a district (`pg_trgm`).
2. Compare only within a group, with today's rules: two independent signals and no conflict.
3. Join automatically, separate, or ask a person. Every decision keeps its signals and can be undone.

This should reduce 5 billion pairs to a few million.

### 7. Database

- **Indexes** first: district and status, expiry date of evidence, trigram index on names. Measure before adding more.
- **Partitions** by month for the execution log and stored pages, because these grow fastest and are deleted by age.
- **Page texts** move to object storage. The database keeps the quotes, the checksum and the address.
- A read replica serves lists and analytics when they slow down the writes.
- A connection pooler sits between many workers and the database, as it does today.

### 8. Caching

Search results for some days, robots.txt for a day, and the reading of a page for as long as its checksum and the prompt version stay the same. The fixed part of each prompt uses the prompt cache of the model provider.

### 9. The right model for each step

| Work | Model |
|---|---|
| Is this page about solar work in the area? | None: keywords and rules |
| Reading a normal page | Small model, in batches at a lower price when nobody is waiting |
| Contradictions, unclear identity | Stronger model |
| Telugu campaign texts | The model that wins a comparison read by Telugu speakers |

A set of cases judged by people decides on every change of model or prompt. The model is already a setting for each step.

### 10. People look where it matters

With 100,000 profiles, thousands of cases will be unclear. They are sorted by the value of an answer: a firm that a current goal needs, a high fit with one missing proof, a contradiction, or a duplicate that affects a campaign. The rest waits. A random sample is added, because otherwise nobody would notice mistakes in the results that look certain.

### 11. Seeing what happens

- One trace for each business across all its jobs (OpenTelemetry), with today's log entries as its steps.
- Dashboards for the age of the oldest job, the error rate of each source, the cost of each verified lead and the share of expired evidence.
- Alarms on these figures, and a spending limit for each day besides the one for each run.

## In what order

| When | Do |
|---|---|
| More than two districts | Goal searches known businesses first, evidence with expiry dates, checksums for registers and pages |
| About 5,000 profiles, or runs that wait for each other | Small jobs, several workers, shared limits for each site, groups for duplicates |
| About 25,000 profiles | Partitions, object storage, sorted review list, batches and model routing |
| 100,000 profiles | Growing worker group, read replica, tracing across all jobs |

## What must not change

Scores, limits and approvals stay in code and in the database. Every fact keeps its source. Contact details are removed before anything is stored. A person approves each campaign. More businesses only make these rules more important.
