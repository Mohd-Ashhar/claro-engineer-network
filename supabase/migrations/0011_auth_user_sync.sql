-- Supabase Auth inserts a user first and writes app_metadata in a second
-- statement, so the insert trigger alone never sees the role.

create function public.handle_auth_user_change() returns trigger
language plpgsql security definer set search_path = '' as $$
declare
  v_role text := new.raw_app_meta_data ->> 'claro_role';
begin
  if v_role is distinct from (old.raw_app_meta_data ->> 'claro_role') then
    -- Removing the role removes access.
    update public.users
       set role = coalesce(v_role, role), is_active = v_role is not null
     where id = new.id;
  end if;
  if new.email is distinct from old.email then
    update public.users set email = new.email where id = new.id;
  end if;
  return new;
end $$;

-- Other account changes, such as a sign-in, must not reactivate a user who has
-- been deactivated in public.users.
create trigger on_auth_user_changed after update of raw_app_meta_data, email on auth.users
  for each row execute function public.handle_auth_user_change();

revoke execute on function public.handle_auth_user_change() from public, anon, authenticated;
