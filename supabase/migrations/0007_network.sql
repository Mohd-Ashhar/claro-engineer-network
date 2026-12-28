-- Engineer registrations, points, tester outcomes and learning.

create table public.registrations (
  id               uuid primary key default gen_random_uuid(),
  campaign_id      uuid not null references public.campaigns (id),
  -- Sent by the form so that a double tap creates one registration.
  submission_id    uuid not null unique,
  full_name        text not null check (char_length(full_name) between 2 and 120),
  -- Shown on the leaderboard instead of the full name.
  display_name     text not null check (char_length(display_name) between 2 and 40),
  business_name    text check (char_length(business_name) <= 160),
  member_type      text not null check (member_type in ('engineer', 'contractor', 'agency')),
  district         text not null,
  state            text not null,
  years_experience integer not null check (years_experience between 0 and 60),
  solar_experience boolean not null,
  services         jsonb not null default '[]',
  consent_given    boolean not null check (consent_given),
  consent_version  text not null,
  registered_at    timestamptz not null default now(),
  created_at       timestamptz not null default now()
);
create index registrations_campaign_idx on public.registrations (campaign_id);
create index registrations_area_idx on public.registrations (state, district);

create table public.leaderboard_points (
  id              uuid primary key default gen_random_uuid(),
  registration_id uuid not null references public.registrations (id) on delete cascade,
  points          integer not null check (points between 0 and 100),
  reason          text not null
                  check (reason in ('joined', 'solar_experience', 'multiple_services')),
  created_at      timestamptz not null default now(),
  unique (registration_id, reason)
);

create table public.campaign_events (
  id                uuid primary key default gen_random_uuid(),
  campaign_id       uuid not null references public.campaigns (id),
  event_type        text not null check (event_type in ('opened', 'joined', 'ignored')),
  registration_id   uuid references public.registrations (id) on delete cascade,
  tester_identifier text check (tester_identifier ~ '^T[0-9]{2,4}$'),
  recorded_by       uuid references public.users (id),
  event_metadata    jsonb not null default '{}',
  created_at        timestamptz not null default now(),
  check (registration_id is not null or tester_identifier is not null),
  unique (campaign_id, tester_identifier, event_type)
);
create index campaign_events_registration_idx on public.campaign_events (registration_id);

create table public.learning_recommendations (
  id                 uuid primary key default gen_random_uuid(),
  campaign_id        uuid not null references public.campaigns (id),
  recommendation     text not null,
  supporting_metrics jsonb not null,
  sample_size        integer not null check (sample_size > 0),
  confidence_level   text not null check (confidence_level in ('preliminary', 'low', 'moderate')),
  created_at         timestamptz not null default now()
);
create index learning_recommendations_campaign_idx on public.learning_recommendations (campaign_id);
