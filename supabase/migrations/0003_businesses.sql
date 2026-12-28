-- Canonical businesses, their locations and identifiers, and their link to runs.

create table public.businesses (
  id                    uuid primary key default gen_random_uuid(),
  -- Set when the record is first extracted, so a retried node cannot insert it twice.
  extraction_key        text not null unique,
  canonical_name        text not null,
  normalized_name       text not null,
  business_type         text not null default 'unknown'
                        check (business_type in ('solar_epc', 'solar_contractor', 'installation_agency',
                                                 'maintenance_provider', 'independent_business', 'unknown')),
  website_url           text,
  district              text,
  state                 text,
  city                  text,
  service_categories    jsonb not null default '[]',
  description           text,
  operational_status    text not null default 'unknown'
                        check (operational_status in ('active', 'inactive', 'unknown')),
  evidence_trust_score  numeric(5, 2) check (evidence_trust_score between 0 and 100),
  partnership_fit_score numeric(5, 2) check (partnership_fit_score between 0 and 100),
  verification_status   text not null default 'unverified'
                        check (verification_status in ('unverified', 'verified', 'partially_verified',
                                                       'needs_review', 'insufficient_evidence')),
  last_verified_at      timestamptz,
  -- A merged record is kept and points at the surviving one.
  merged_into_id        uuid references public.businesses (id) on delete cascade,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  check (merged_into_id is null or merged_into_id <> id)
);
create index businesses_canonical_idx on public.businesses (normalized_name) where merged_into_id is null;
create index businesses_merged_into_idx on public.businesses (merged_into_id) where merged_into_id is not null;
create index businesses_status_idx on public.businesses (verification_status) where merged_into_id is null;
create trigger businesses_updated_at before update on public.businesses
  for each row execute function public.set_updated_at();

create table public.business_locations (
  id                 uuid primary key default gen_random_uuid(),
  business_id        uuid not null references public.businesses (id) on delete cascade,
  location_type      text not null default 'unknown'
                     check (location_type in ('registered_office', 'branch', 'service_area', 'unknown')),
  town               text,
  district           text,
  state              text,
  pin_code           text check (pin_code ~ '^[1-9][0-9]{5}$'),
  -- Keyed hash of door number and PIN. Lets two addresses be compared without
  -- keeping the street address, which may be somebody's home.
  address_key        text,
  is_primary         boolean not null default false,
  source_document_id uuid references public.source_documents (id) on delete set null,
  created_at         timestamptz not null default now(),
  unique nulls not distinct (business_id, location_type, district, town, pin_code)
);
create index business_locations_address_key_idx on public.business_locations (address_key)
  where address_key is not null;

create table public.business_identifiers (
  id                 uuid primary key default gen_random_uuid(),
  business_id        uuid not null references public.businesses (id) on delete cascade,
  issuer             text not null,
  -- GSTIN is deliberately absent: it embeds the owner's PAN.
  identifier_type    text not null
                     check (identifier_type in ('tgredco_registration', 'cin', 'llpin', 'web_domain')),
  value              text not null,
  source_document_id uuid references public.source_documents (id) on delete set null,
  created_at         timestamptz not null default now(),
  -- Unique per business only. Two unmerged records may share an identifier while
  -- a person decides whether they are the same firm.
  unique (business_id, issuer, identifier_type, value)
);
create index business_identifiers_lookup_idx on public.business_identifiers (identifier_type, value);

create table public.research_run_businesses (
  research_run_id           uuid not null references public.research_runs (id) on delete cascade,
  business_id               uuid not null references public.businesses (id) on delete cascade,
  discovered_via            text not null,
  is_new                    boolean not null default true,
  area_match                text not null check (area_match in ('based_in', 'serves')),
  selected_for_verification boolean not null default false,
  selection_reason          text,
  verification_result_id    uuid,
  created_at                timestamptz not null default now(),
  primary key (research_run_id, business_id)
);
create index research_run_businesses_business_idx on public.research_run_businesses (business_id);

create table public.duplicate_candidates (
  id              uuid primary key default gen_random_uuid(),
  research_run_id uuid not null references public.research_runs (id) on delete cascade,
  business_a_id   uuid not null references public.businesses (id) on delete cascade,
  business_b_id   uuid not null references public.businesses (id) on delete cascade,
  name_similarity numeric(5, 2) not null,
  rule            text not null,
  signals         jsonb not null default '{}',
  decision        text not null default 'pending'
                  check (decision in ('pending', 'auto_merged', 'human_merged', 'kept_separate')),
  decided_by      uuid references public.users (id),
  decided_at      timestamptz,
  created_at      timestamptz not null default now(),
  check (business_a_id < business_b_id),
  unique (research_run_id, business_a_id, business_b_id)
);
create index duplicate_candidates_pending_idx on public.duplicate_candidates (research_run_id)
  where decision = 'pending';
