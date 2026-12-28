-- Transactional outbox. A decision and the event that resumes the workflow are
-- written in the same transaction, so neither can exist without the other.

create table public.workflow_outbox (
  id              bigint generated always as identity primary key,
  research_run_id uuid not null references public.research_runs (id) on delete cascade,
  event_type      text not null check (event_type in ('plan_confirmed', 'campaign_decided')),
  dedupe_key      text not null unique,
  payload         jsonb not null default '{}',
  status          text not null default 'pending'
                  check (status in ('pending', 'done', 'dead')),
  attempts        integer not null default 0,
  available_at    timestamptz not null default now(),
  locked_until    timestamptz,
  last_error      text,
  created_at      timestamptz not null default now(),
  processed_at    timestamptz
);
create index workflow_outbox_pending_idx on public.workflow_outbox (available_at, id)
  where status = 'pending';
create index workflow_outbox_run_idx on public.workflow_outbox (research_run_id);
