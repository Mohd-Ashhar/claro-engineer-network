-- What a reviewer approves is exactly what stays: texts are locked like offers,
-- and a campaign with open problems can neither be submitted nor approved.

-- The column holds every open problem, about offers or about wording.
alter table public.campaigns rename column offer_violations to problems;

-- 1. Messages change only while the campaign is undecided.
create function public.lock_campaign_for_message_change() returns trigger
language plpgsql set search_path = '' as $$
declare
  v_campaign_id uuid := case when tg_op = 'DELETE' then old.campaign_id else new.campaign_id end;
  v_status text;
begin
  if tg_op = 'UPDATE' and new.campaign_id <> old.campaign_id then
    raise exception 'message_cannot_move' using errcode = 'check_violation';
  end if;
  select campaign_status into v_status
    from public.campaigns where id = v_campaign_id for update;
  -- Status is null only while the campaign itself is being deleted.
  if v_status is not null and v_status not in ('draft', 'pending_approval', 'needs_revision') then
    raise exception 'campaign_locked' using errcode = 'check_violation',
      detail = 'Texts cannot change after a campaign has been decided';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger campaign_messages_lock before insert or update or delete on public.campaign_messages
  for each row execute function public.lock_campaign_for_message_change();

-- 2. The same for the texts on the campaign itself, and no step forward with open problems.
create function public.guard_campaign_content() returns trigger
language plpgsql set search_path = '' as $$
begin
  if old.campaign_status not in ('draft', 'pending_approval', 'needs_revision')
     and (new.campaign_name, new.campaign_angle, new.value_proposition, new.target_audience,
          new.campaign_objective, new.rationale, new.version, new.proposed_budget)
         is distinct from
         (old.campaign_name, old.campaign_angle, old.value_proposition, old.target_audience,
          old.campaign_objective, old.rationale, old.version, old.proposed_budget) then
    raise exception 'campaign_locked' using errcode = 'check_violation',
      detail = 'Texts cannot change after a campaign has been decided';
  end if;
  if new.campaign_status <> old.campaign_status and new.campaign_status in ('pending_approval', 'approved')
     and old.campaign_status <> 'paused' and new.problems <> '[]'::jsonb then
    raise exception 'campaign_has_problems' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger campaigns_content_guard before update on public.campaigns
  for each row execute function public.guard_campaign_content();

-- 3. A campaign speaks for Claro. Partners answer through the registration link, never
--    through a phone number or address that a model may have made up.
create trigger no_contact_info before insert or update on public.campaigns
  for each row execute function public.reject_contact_info(
    'campaign_name', 'campaign_angle', 'value_proposition', 'target_audience', 'campaign_objective',
    'rationale', 'problems');
create trigger no_contact_info before insert or update on public.campaign_messages
  for each row execute function public.reject_contact_info('subject', 'message_body', 'follow_up_body');
create trigger no_contact_info before insert or update on public.campaign_offers
  for each row execute function public.reject_contact_info('offer_description', 'eligibility_conditions');

revoke execute on function public.lock_campaign_for_message_change(), public.guard_campaign_content()
  from public, anon, authenticated;
