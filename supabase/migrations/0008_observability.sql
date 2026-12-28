-- Execution logs, human evaluations and provider pricing.

create table public.agent_execution_logs (
  id               uuid primary key default gen_random_uuid(),
  research_run_id  uuid references public.research_runs (id) on delete cascade,
  agent_name       text not null,
  node_name        text not null,
  tool_name        text,
  input_summary    jsonb not null default '{}',
  output_summary   jsonb not null default '{}',
  execution_status text not null check (execution_status in ('started', 'succeeded', 'failed', 'skipped')),
  attempt          integer not null default 1,
  duration_ms      integer,
  model            text,
  input_tokens     integer not null default 0,
  output_tokens    integer not null default 0,
  estimated_cost   numeric(12, 6) not null default 0,
  cost_category    text not null default 'none' check (cost_category in ('llm', 'search', 'none')),
  error_message    text,
  created_at       timestamptz not null default now()
);
create index agent_execution_logs_run_idx on public.agent_execution_logs (research_run_id, created_at);
create index agent_execution_logs_created_idx on public.agent_execution_logs (created_at desc);

create table public.ai_evaluations (
  id                  uuid primary key default gen_random_uuid(),
  research_run_id     uuid not null references public.research_runs (id) on delete cascade,
  business_id         uuid references public.businesses (id) on delete set null,
  evaluation_category text not null
                      check (evaluation_category in ('extraction', 'deduplication', 'verification',
                                                     'trust_scoring', 'campaign_quality')),
  case_key            text not null,
  ai_output           jsonb not null,
  -- Both stay null until a person has assessed the case.
  human_assessment    jsonb,
  passed              boolean,
  evaluator_id        uuid references public.users (id),
  evaluator_notes     text,
  assessed_at         timestamptz,
  created_at          timestamptz not null default now(),
  unique (research_run_id, evaluation_category, case_key),
  check ((human_assessment is null) = (passed is null)),
  check (human_assessment is null or evaluator_id is not null)
);

create table public.provider_pricing (
  id             uuid primary key default gen_random_uuid(),
  provider       text not null,
  sku            text not null,
  -- The tier applies when a prompt has at least this many tokens.
  min_prompt_tokens integer not null default 0,
  input_per_mtok       numeric(12, 6) not null default 0,
  output_per_mtok      numeric(12, 6) not null default 0,
  cache_read_per_mtok  numeric(12, 6) not null default 0,
  cache_write_per_mtok numeric(12, 6) not null default 0,
  per_unit             numeric(12, 6) not null default 0,
  source_note    text not null,
  effective_from date not null,
  unique (provider, sku, min_prompt_tokens, effective_from)
);
insert into public.provider_pricing
  (provider, sku, min_prompt_tokens, input_per_mtok, output_per_mtok, cache_read_per_mtok,
   cache_write_per_mtok, per_unit, source_note, effective_from)
values
  ('anthropic', 'claude-haiku-5-5', 0,      0.10, 0.50, 0.01, 0.125, 0, 'Anthropic list price, prompts up to 100K tokens', '2026-12-01'),
  ('anthropic', 'claude-haiku-5-5', 100001, 0.50, 2.50, 0.05, 0.625, 0, 'Anthropic list price, prompts over 100K tokens', '2026-12-01'),
  ('tavily', 'search_credit', 0, 0, 0, 0, 0, 0.008, 'Tavily pay-as-you-go price per credit; free tier credits cost nothing', '2026-12-01');
