-- Claim-level evidence. Authenticity, grounding and freshness are separate
-- judgments and are never combined into one number.

create table public.business_evidence (
  id                    uuid primary key default gen_random_uuid(),
  business_id           uuid not null references public.businesses (id) on delete cascade,
  original_business_id  uuid not null,
  source_document_id    uuid not null references public.source_documents (id) on delete cascade,
  research_run_id       uuid not null references public.research_runs (id) on delete cascade,
  claim_type            text not null
                        check (claim_type in ('business_identity', 'solar_services', 'geographic_presence',
                                              'vendor_empanelment', 'operational_activity', 'experience',
                                              'contact_information')),
  claim_value           jsonb not null default '{}',
  evidence_excerpt      text not null check (char_length(evidence_excerpt) between 3 and 1200),
  excerpt_hash          text generated always as (md5(evidence_excerpt)) stored,
  source_url            text not null,
  evidence_status       text not null
                        check (evidence_status in ('supports', 'contradicts', 'inconclusive', 'outdated')),
  confidence            numeric(5, 2) check (confidence between 0 and 1),
  source_authenticity   text not null
                        check (source_authenticity in ('official', 'first_party', 'independent_media',
                                                       'directory', 'unverified')),
  authenticity_basis    text not null,
  claim_grounding       text not null check (claim_grounding in ('grounded', 'partial')),
  grounding_basis       text not null,
  information_freshness text not null
                        check (information_freshness in ('under_1_year', '1_to_2_years', '2_to_3_years',
                                                         'older', 'undated')),
  evidence_date         date,
  date_basis            text not null default 'none',
  retrieved_at          timestamptz not null,
  created_at            timestamptz not null default now(),
  unique (original_business_id, source_document_id, claim_type, excerpt_hash),
  check ((evidence_date is null) = (information_freshness = 'undated'))
);
create index business_evidence_business_idx on public.business_evidence (business_id, claim_type);
create index business_evidence_run_idx on public.business_evidence (research_run_id);

create table public.verification_results (
  id                           uuid primary key default gen_random_uuid(),
  business_id                  uuid not null references public.businesses (id) on delete cascade,
  research_run_id              uuid not null references public.research_runs (id) on delete cascade,
  scoring_version              text not null,
  identity_score               numeric(5, 2) not null,
  industry_relevance_score     numeric(5, 2) not null,
  geographic_relevance_score   numeric(5, 2) not null,
  source_recency_score         numeric(5, 2) not null,
  corroboration_score          numeric(5, 2) not null,
  operational_evidence_score   numeric(5, 2) not null,
  evidence_trust_score         numeric(5, 2) not null check (evidence_trust_score between 0 and 100),
  partnership_fit_score        numeric(5, 2) not null check (partnership_fit_score between 0 and 100),
  trust_breakdown              jsonb not null,
  fit_breakdown                jsonb not null,
  verification_status          text not null
                               check (verification_status in ('verified', 'partially_verified',
                                                              'needs_review', 'insufficient_evidence')),
  status_reason                text not null,
  verification_summary         text,
  mismatches                   jsonb not null default '[]',
  missing_evidence             jsonb not null default '[]',
  recommendation               text,
  verified_at                  timestamptz not null default now(),
  created_at                   timestamptz not null default now(),
  unique (research_run_id, business_id)
);
create index verification_results_business_idx on public.verification_results (business_id, verified_at desc);

alter table public.research_run_businesses
  add constraint research_run_businesses_verification_fk
  foreign key (verification_result_id) references public.verification_results (id) on delete set null;

create table public.reviewer_notes (
  id          uuid primary key default gen_random_uuid(),
  business_id uuid not null references public.businesses (id) on delete cascade,
  author_id   uuid not null references public.users (id),
  note        text not null check (char_length(note) between 1 and 2000),
  created_at  timestamptz not null default now()
);
create index reviewer_notes_business_idx on public.reviewer_notes (business_id);
