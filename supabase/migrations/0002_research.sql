-- Goals, research runs, search plans and public source documents.

create table public.acquisition_goals (
  id                uuid primary key default gen_random_uuid(),
  created_by        uuid not null references public.users (id),
  original_goal     text not null check (char_length(original_goal) between 10 and 1000),
  target_count      integer not null check (target_count between 1 and 200),
  discovery_target  integer not null default 50 check (discovery_target between 1 and 200),
  target_district   text not null,
  target_state      text not null,
  target_categories jsonb not null default '[]',
  target_languages  jsonb not null default '["en", "te"]',
  research_status   text not null default 'created'
                    check (research_status in ('created', 'running', 'completed', 'failed', 'cancelled')),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
create index acquisition_goals_created_by_idx on public.acquisition_goals (created_by);
create trigger acquisition_goals_updated_at before update on public.acquisition_goals
  for each row execute function public.set_updated_at();

-- The run id is also the LangGraph thread id.
create table public.research_runs (
  id                          uuid primary key default gen_random_uuid(),
  goal_id                     uuid not null references public.acquisition_goals (id),
  status                      text not null default 'pending'
                              check (status in ('pending', 'running', 'paused', 'completed', 'failed', 'cancelled')),
  current_node                text,
  execution_config            jsonb not null default '{}',
  search_plan                 jsonb,
  final_summary               jsonb,
  total_businesses_discovered integer not null default 0,
  total_businesses_verified   integer not null default 0,
  total_errors                integer not null default 0,
  total_tokens                integer not null default 0,
  estimated_ai_cost           numeric(12, 6) not null default 0,
  estimated_search_cost       numeric(12, 6) not null default 0,
  error_message               text,
  locked_by                   text,
  heartbeat_at                timestamptz,
  started_at                  timestamptz,
  completed_at                timestamptz,
  reviewed_by                 uuid references public.users (id),
  reviewed_at                 timestamptz,
  purge_after                 timestamptz,
  purged_at                   timestamptz,
  created_at                  timestamptz not null default now(),
  updated_at                  timestamptz not null default now()
);
create index research_runs_goal_idx on public.research_runs (goal_id);
create index research_runs_claimable_idx on public.research_runs (status, heartbeat_at);
create index research_runs_purge_idx on public.research_runs (purge_after)
  where purge_after is not null and purged_at is null;
create trigger research_runs_updated_at before update on public.research_runs
  for each row execute function public.set_updated_at();

create table public.search_queries (
  id               uuid primary key default gen_random_uuid(),
  research_run_id  uuid not null references public.research_runs (id) on delete cascade,
  query            text not null,
  category         text not null,
  source_provider  text not null,
  execution_status text not null default 'pending'
                   check (execution_status in ('pending', 'succeeded', 'failed', 'skipped')),
  results_count    integer not null default 0,
  error_message    text,
  created_at       timestamptz not null default now(),
  unique (research_run_id, source_provider, query)
);

create table public.source_documents (
  id                uuid primary key default gen_random_uuid(),
  research_run_id   uuid not null references public.research_runs (id) on delete cascade,
  search_query_id   uuid references public.search_queries (id) on delete set null,
  source_url        text not null,
  canonical_url     text not null,
  source_type       text not null
                    check (source_type in ('official_register', 'company_website', 'news', 'directory', 'other')),
  source_name       text not null,
  -- Documents from one publisher never corroborate each other.
  publisher_family  text not null,
  -- search_snippet: the page itself was never requested, only the search result kept.
  access_mode       text not null check (access_mode in ('fetched', 'search_snippet')),
  content_hash      text,
  content_text      text,
  extracted_content jsonb not null default '{}',
  redaction_counts  jsonb not null default '{}',
  retrieved_at      timestamptz not null default now(),
  published_at      timestamptz,
  date_basis        text not null default 'none'
                    check (date_basis in ('explicit_date', 'document_year', 'page_metadata', 'none')),
  extraction_status text not null default 'pending'
                    check (extraction_status in ('pending', 'extracted', 'no_business', 'failed', 'blocked')),
  error_message     text,
  created_at        timestamptz not null default now(),
  unique (research_run_id, canonical_url),
  check ((published_at is null) = (date_basis = 'none'))
);
create index source_documents_status_idx on public.source_documents (research_run_id, extraction_status);
