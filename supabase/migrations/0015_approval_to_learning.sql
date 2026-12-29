-- From the decision on a campaign to what is learned from it.

-- 1. The analysis of outcomes is started by a person and done by the worker.
alter table public.workflow_outbox drop constraint workflow_outbox_event_type_check;
alter table public.workflow_outbox add constraint workflow_outbox_event_type_check
  check (event_type in ('plan_confirmed', 'campaign_decided', 'learning_requested'));

-- 2. A campaign is approved once, and whoever turns one down says why.
create unique index approvals_one_approval_idx on public.approvals (campaign_id) where action = 'approved';
alter table public.approvals add constraint approvals_reason_given
  check (action = 'approved' or char_length(btrim(coalesce(comments, ''))) >= 3);

-- 3. One registration joins once.
create unique index campaign_events_registration_once_idx on public.campaign_events (registration_id, event_type);

-- 4. Text that people type about a campaign, and what the model writes about its outcomes.
create trigger no_contact_info before insert or update on public.approvals
  for each row execute function public.reject_contact_info('comments');
create trigger no_contact_info before insert or update on public.campaign_events
  for each row execute function public.reject_contact_info('event_metadata');
create trigger no_contact_info before insert or update on public.learning_recommendations
  for each row execute function public.reject_contact_info('recommendation', 'supporting_metrics');

-- 5. What someone consented to, the points they got and the link they used are never rewritten.
revoke update on public.campaign_invitations, public.registrations, public.leaderboard_points,
                 public.campaign_events, public.learning_recommendations from app_backend;
