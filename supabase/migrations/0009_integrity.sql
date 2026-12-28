-- Rules the database enforces itself, so no code path can skip them.

-- 1. Contact details never reach storage. The application redacts first; this
--    trigger is the backstop. Arguments are the columns to check.
create function public.contains_contact_info(p_text text) returns boolean
language sql immutable set search_path = '' as $$
  select coalesce(
    p_text ~* '(^|[^0-9a-z])(\+?91[ .-]?|0)?[6-9][0-9]{4}[ .-]?[0-9]{5}([^0-9a-z]|$)'
    or p_text ~* '[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}',
    false)
$$;

create function public.reject_contact_info() returns trigger
language plpgsql set search_path = '' as $$
declare
  v_row jsonb := to_jsonb(new);
  v_column text;
begin
  foreach v_column in array tg_argv loop
    if public.contains_contact_info(v_row ->> v_column) then
      -- The value itself is left out, since errors are logged.
      raise exception 'contact_info_rejected' using
        errcode = 'check_violation',
        detail = format('%s.%s contains a phone number or email address', tg_table_name, v_column);
    end if;
  end loop;
  return new;
end $$;

create trigger no_contact_info before insert or update on public.source_documents
  for each row execute function public.reject_contact_info(
    'source_url', 'canonical_url', 'source_name', 'content_text', 'extracted_content', 'error_message');
create trigger no_contact_info before insert or update on public.business_evidence
  for each row execute function public.reject_contact_info('claim_value', 'evidence_excerpt', 'source_url');
create trigger no_contact_info before insert or update on public.search_queries
  for each row execute function public.reject_contact_info('query', 'error_message');
create trigger no_contact_info before insert or update on public.agent_execution_logs
  for each row execute function public.reject_contact_info('input_summary', 'output_summary', 'error_message');
create trigger no_contact_info before insert or update on public.workflow_outbox
  for each row execute function public.reject_contact_info('payload', 'last_error');
create trigger no_contact_info before insert or update on public.businesses
  for each row execute function public.reject_contact_info('canonical_name', 'website_url', 'description');
create trigger no_contact_info before insert or update on public.registrations
  for each row execute function public.reject_contact_info('full_name', 'display_name', 'business_name');

-- 2. The per-engineer limit covers every offer in a campaign together. Locking
--    the campaign first makes simultaneous edits queue instead of racing.
create function public.lock_campaign_for_offer_change() returns trigger
language plpgsql set search_path = '' as $$
declare
  v_campaign_id uuid := case when tg_op = 'DELETE' then old.campaign_id else new.campaign_id end;
  v_status text;
begin
  if tg_op = 'UPDATE' and new.campaign_id <> old.campaign_id then
    raise exception 'offer_cannot_move' using errcode = 'check_violation';
  end if;
  select campaign_status into v_status
    from public.campaigns where id = v_campaign_id for update;
  -- Status is null only while the campaign itself is being deleted.
  if v_status is not null and v_status not in ('draft', 'pending_approval', 'needs_revision') then
    raise exception 'offer_locked' using errcode = 'check_violation',
      detail = 'Offers cannot change after a campaign has been decided';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;

create function public.check_combined_reward() returns trigger
language plpgsql set search_path = '' as $$
declare
  v_combined numeric;
begin
  select sum(reward_per_engineer) into v_combined
    from public.campaign_offers where campaign_id = new.campaign_id;
  if v_combined > 1000 then
    raise exception 'reward_limit_exceeded' using errcode = 'check_violation',
      detail = format('Combined reward per engineer is %s, the limit is 1000', v_combined);
  end if;
  return null;
end $$;

create trigger campaign_offers_lock before insert or update or delete on public.campaign_offers
  for each row execute function public.lock_campaign_for_offer_change();
create trigger campaign_offers_combined_reward after insert or update on public.campaign_offers
  for each row execute function public.check_combined_reward();

-- 3. The only way to approve a campaign. It locks the campaign, then the shared
--    pool, and recomputes every figure from the stored offers.
create function public.commit_campaign_budget(p_campaign_id uuid, p_reviewer_id uuid, p_version integer)
returns numeric
language plpgsql security definer set search_path = '' as $$
declare
  v_campaign public.campaigns;
  v_pool public.budget_pools;
  v_offers integer;
  v_per_engineer numeric;
  v_total numeric;
begin
  select * into v_campaign from public.campaigns where id = p_campaign_id for update;
  if not found then
    raise exception 'campaign_not_found' using errcode = 'no_data_found';
  end if;
  if not exists (select 1 from public.users
                 where id = p_reviewer_id and is_active and role in ('admin', 'reviewer')) then
    raise exception 'reviewer_not_permitted' using errcode = 'insufficient_privilege';
  end if;
  if v_campaign.campaign_status <> 'pending_approval' then
    raise exception 'invalid_transition' using errcode = 'check_violation',
      detail = format('Campaign is %s', v_campaign.campaign_status);
  end if;
  if v_campaign.version <> p_version then
    raise exception 'stale_version' using errcode = 'check_violation',
      detail = format('Reviewed version %s, current version %s', p_version, v_campaign.version);
  end if;

  select count(*), coalesce(sum(reward_per_engineer), 0), coalesce(sum(total_allocated_budget), 0)
    into v_offers, v_per_engineer, v_total
    from public.campaign_offers where campaign_id = p_campaign_id;
  if v_offers = 0 then
    raise exception 'offer_missing' using errcode = 'check_violation';
  end if;
  if v_per_engineer > 1000 then
    raise exception 'reward_limit_exceeded' using errcode = 'check_violation';
  end if;

  select * into strict v_pool from public.budget_pools where name = 'global' for update;
  if v_pool.committed_amount + v_total > v_pool.total_limit then
    raise exception 'budget_exceeded' using errcode = 'check_violation',
      detail = format('Needs %s, only %s remains', v_total, v_pool.total_limit - v_pool.committed_amount);
  end if;

  update public.budget_pools
     set committed_amount = committed_amount + v_total, updated_at = now()
   where id = v_pool.id;
  update public.campaigns
     set campaign_status = 'approved', proposed_budget = v_total, committed_budget = v_total,
         approved_by = p_reviewer_id, approved_at = now()
   where id = p_campaign_id;
  return v_pool.total_limit - v_pool.committed_amount - v_total;
end $$;

-- 4. Campaign status can only follow the allowed path, and "approved" is only
--    valid with a reviewer and a commitment that matches the offers.
create function public.guard_campaign_status() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.campaign_status = old.campaign_status then
    if old.approved_at is not null and new.committed_budget <> old.committed_budget then
      raise exception 'commitment_locked' using errcode = 'check_violation';
    end if;
    return new;
  end if;
  if not (case old.campaign_status
            when 'draft'            then new.campaign_status in ('pending_approval')
            when 'pending_approval' then new.campaign_status in ('approved', 'rejected', 'needs_revision')
            when 'needs_revision'   then new.campaign_status in ('pending_approval')
            when 'approved'         then new.campaign_status in ('paused', 'completed')
            when 'paused'           then new.campaign_status in ('approved', 'completed')
            else false
          end) then
    raise exception 'invalid_transition' using errcode = 'check_violation',
      detail = format('%s to %s', old.campaign_status, new.campaign_status);
  end if;
  if new.campaign_status = 'approved' and (
       new.approved_by is null or new.approved_at is null
       or new.committed_budget is distinct from
          (select sum(total_allocated_budget) from public.campaign_offers where campaign_id = new.id)) then
    raise exception 'approval_requires_commitment' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger campaigns_status_guard before update on public.campaigns
  for each row execute function public.guard_campaign_status();

create function public.campaigns_start_undecided() returns trigger
language plpgsql set search_path = '' as $$
begin
  if new.campaign_status not in ('draft', 'pending_approval') or new.committed_budget <> 0
     or new.approved_at is not null then
    raise exception 'campaign_must_start_undecided' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger campaigns_start_undecided before insert on public.campaigns
  for each row execute function public.campaigns_start_undecided();

-- 5. Approval history cannot be rewritten.
create function public.reject_change() returns trigger
language plpgsql set search_path = '' as $$
begin
  raise exception '%_is_append_only', tg_table_name using errcode = 'insufficient_privilege';
end $$;
create trigger approvals_append_only before update or delete on public.approvals
  for each row execute function public.reject_change();
create trigger approvals_no_truncate before truncate on public.approvals
  for each statement execute function public.reject_change();

-- 6. Invitations and registrations require an approved campaign.
create function public.require_approved_campaign() returns trigger
language plpgsql set search_path = '' as $$
begin
  if not exists (select 1 from public.campaigns
                 where id = new.campaign_id and campaign_status = 'approved') then
    raise exception 'campaign_not_approved' using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger invitations_require_approval before insert on public.campaign_invitations
  for each row execute function public.require_approved_campaign();
create trigger registrations_require_approval before insert on public.registrations
  for each row execute function public.require_approved_campaign();
