-- Segments, campaigns, offers, the shared budget and approvals.

create table public.business_segments (
  id                  uuid primary key default gen_random_uuid(),
  research_run_id     uuid not null references public.research_runs (id) on delete cascade,
  segment_key         text not null
                      check (segment_key in ('established_epc', 'small_contractors', 'independent_engineering')),
  segment_name        text not null,
  segment_description text not null,
  selection_criteria  jsonb not null default '{}',
  created_at          timestamptz not null default now(),
  unique (research_run_id, segment_key)
);

create table public.business_segment_members (
  id          uuid primary key default gen_random_uuid(),
  segment_id  uuid not null references public.business_segments (id) on delete cascade,
  business_id uuid not null references public.businesses (id) on delete cascade,
  fit_reason  text not null,
  created_at  timestamptz not null default now(),
  unique (segment_id, business_id)
);
create index business_segment_members_business_idx on public.business_segment_members (business_id);

create table public.campaigns (
  id                 uuid primary key default gen_random_uuid(),
  research_run_id    uuid not null references public.research_runs (id),
  segment_id         uuid not null references public.business_segments (id),
  campaign_name      text not null,
  campaign_angle     text not null,
  value_proposition  text not null,
  target_audience    text not null,
  campaign_objective text not null,
  rationale          text not null,
  campaign_status    text not null default 'draft'
                     check (campaign_status in ('draft', 'pending_approval', 'needs_revision', 'approved',
                                                'rejected', 'paused', 'completed')),
  -- Incremented on every edit. An approval names the version the reviewer read.
  version            integer not null default 1,
  offer_violations   jsonb not null default '[]',
  proposed_budget    numeric(12, 2) not null default 0 check (proposed_budget >= 0),
  committed_budget   numeric(12, 2) not null default 0 check (committed_budget >= 0),
  spent_budget       numeric(12, 2) not null default 0 check (spent_budget >= 0),
  approved_by        uuid references public.users (id),
  approved_at        timestamptz,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  unique (research_run_id, segment_id),
  check (spent_budget <= committed_budget)
);
create index campaigns_status_idx on public.campaigns (campaign_status);
create trigger campaigns_updated_at before update on public.campaigns
  for each row execute function public.set_updated_at();

create table public.campaign_messages (
  id              uuid primary key default gen_random_uuid(),
  campaign_id     uuid not null references public.campaigns (id) on delete cascade,
  language        text not null check (language in ('en', 'te')),
  message_type    text not null check (message_type in ('initial_outreach', 'follow_up', 'invitation')),
  subject         text,
  message_body    text not null,
  follow_up_body  text,
  generated_by_ai boolean not null default true,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  unique (campaign_id, language, message_type)
);
create trigger campaign_messages_updated_at before update on public.campaign_messages
  for each row execute function public.set_updated_at();

create table public.campaign_offers (
  id                     uuid primary key default gen_random_uuid(),
  campaign_id            uuid not null references public.campaigns (id) on delete cascade,
  offer_type             text not null
                         check (offer_type in ('joining_kit', 'training_support', 'referral_bonus',
                                               'onboarding_assistance', 'faster_payment')),
  offer_description      text not null,
  -- Cost per engineer, including the unit cost of non-cash offers.
  reward_per_engineer    numeric(12, 2) not null check (reward_per_engineer between 0 and 1000),
  target_participants    integer not null check (target_participants between 1 and 1000),
  total_allocated_budget numeric(12, 2) not null,
  eligibility_conditions jsonb not null default '[]',
  created_at             timestamptz not null default now(),
  unique (campaign_id, offer_type),
  check (total_allocated_budget = reward_per_engineer * target_participants)
);

create table public.budget_pools (
  id               uuid primary key default gen_random_uuid(),
  name             text not null unique,
  total_limit      numeric(12, 2) not null check (total_limit between 0 and 50000),
  committed_amount numeric(12, 2) not null default 0 check (committed_amount >= 0),
  updated_at       timestamptz not null default now(),
  constraint budget_pools_within_limit check (committed_amount <= total_limit)
);
insert into public.budget_pools (name, total_limit) values ('global', 50000);

create table public.approvals (
  id               uuid primary key default gen_random_uuid(),
  campaign_id      uuid not null references public.campaigns (id),
  reviewer_id      uuid not null references public.users (id),
  action           text not null check (action in ('approved', 'rejected', 'requested_revision')),
  comments         text,
  campaign_version integer not null,
  previous_status  text not null,
  new_status       text not null,
  created_at       timestamptz not null default now()
);
create index approvals_campaign_idx on public.approvals (campaign_id, created_at);

create table public.campaign_invitations (
  id           uuid primary key default gen_random_uuid(),
  campaign_id  uuid not null unique references public.campaigns (id),
  -- Only the hash is stored. The URL is re-derived from a server-side secret.
  token_hash   text not null unique,
  activated_at timestamptz not null default now()
);
