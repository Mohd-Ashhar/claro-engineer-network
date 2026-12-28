-- Browser roles get nothing. The API connects as app_backend, a login role with
-- only the privileges listed here, instead of the service role.

do $$
begin
  create role app_backend nologin noinherit;
exception when duplicate_object or unique_violation then null;
end $$;

create schema if not exists langgraph;

revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke execute on all functions in schema public from public, anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;

grant usage on schema public, langgraph to app_backend;

do $$
declare
  v_table text;
begin
  for v_table in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table public.%I enable row level security', v_table);
    execute format('create policy backend_access on public.%I for all to app_backend using (true) with check (true)', v_table);
    execute format('grant select, insert, update, delete on public.%I to app_backend', v_table);
  end loop;
end $$;

-- Narrower grants where the general rule is too broad.
revoke insert, update, delete on public.users from app_backend;
revoke insert, update, delete on public.budget_pools from app_backend;
revoke insert, update, delete on public.provider_pricing from app_backend;
revoke update, delete on public.approvals from app_backend;
revoke delete on public.campaigns from app_backend;
-- Money and approval columns change only inside commit_campaign_budget().
revoke update on public.campaigns from app_backend;
grant update (campaign_name, campaign_angle, value_proposition, target_audience, campaign_objective,
              rationale, campaign_status, version, offer_violations, proposed_budget, spent_budget, updated_at)
  on public.campaigns to app_backend;

grant usage on all sequences in schema public to app_backend;
grant execute on function public.commit_campaign_budget(uuid, uuid, integer) to app_backend;
grant execute on function public.contains_contact_info(text) to app_backend;
