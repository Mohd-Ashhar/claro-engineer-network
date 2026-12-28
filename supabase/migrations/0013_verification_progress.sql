-- When a run finished gathering evidence about a business. After a restart,
-- businesses with a value here are not looked up and paid for again.
alter table public.research_run_businesses add column evidence_checked_at timestamptz;
