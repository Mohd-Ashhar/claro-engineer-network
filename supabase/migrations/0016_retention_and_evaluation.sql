-- Deleting research data after its review, and the assessment of AI output by people.

-- 1. Figures are counted from rows. They are kept here once the rows are deleted.
alter table public.research_runs add column final_metrics jsonb;
alter table public.research_runs add constraint research_runs_deleted_after_review
  check (purged_at is null or (reviewed_at is not null and final_metrics is not null));
alter table public.business_segments add column members_deleted integer not null default 0 check (members_deleted >= 0);

-- 2. A case that nobody can judge counts neither for nor against the AI, so it has an assessment but no result.
alter table public.ai_evaluations drop constraint ai_evaluations_check;
alter table public.ai_evaluations add constraint ai_evaluations_result_needs_assessment
  check (passed is null or human_assessment is not null);
-- What the assessment says about the AI output, worked out when it is saved. The report is built from this alone.
alter table public.ai_evaluations add column outcome jsonb;
alter table public.ai_evaluations add constraint ai_evaluations_outcome_needs_assessment
  check (outcome is null or human_assessment is not null);

-- 3. The parts of the evaluation report that only a person can write.
create table public.evaluation_conclusions (
  research_run_id   uuid primary key references public.research_runs (id) on delete cascade,
  worst_mistake     text not null check (char_length(btrim(worst_mistake)) >= 10),
  corrective_action text not null check (char_length(btrim(corrective_action)) >= 10),
  written_by        uuid not null references public.users (id),
  updated_at        timestamptz not null default now()
);
create trigger evaluation_conclusions_updated_at before update on public.evaluation_conclusions
  for each row execute function public.set_updated_at();
alter table public.evaluation_conclusions enable row level security;
create policy backend_access on public.evaluation_conclusions for all to app_backend using (true) with check (true);
grant select, insert, update on public.evaluation_conclusions to app_backend;

-- 4. Text that people type about a case.
create trigger no_contact_info before insert or update on public.ai_evaluations
  for each row execute function public.reject_contact_info('evaluator_notes', 'human_assessment');
create trigger no_contact_info before insert or update on public.evaluation_conclusions
  for each row execute function public.reject_contact_info('worst_mistake', 'corrective_action');

-- 5. Someone may be registering while the campaign is paused or its data is deleted. The lock makes them wait
--    for the outcome instead of slipping through.
create or replace function public.require_approved_campaign() returns trigger
language plpgsql set search_path = '' as $$
begin
  perform 1 from public.campaigns where id = new.campaign_id and campaign_status = 'approved' for share;
  if not found then
    raise exception 'campaign_not_approved' using errcode = 'check_violation';
  end if;
  return new;
end $$;
