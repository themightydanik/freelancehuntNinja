begin;
-- A server token belongs to exactly one verified workspace. Provision out of band.
create table public.sync_accounts (
 owner_id uuid primary key references auth.users on delete cascade,
 freelancer_id bigint not null unique check(freelancer_id>0),
 manual_allowed boolean not null default false
);
alter table public.sync_accounts enable row level security;
revoke all on public.sync_accounts from public,anon,authenticated;
grant select on public.sync_accounts to authenticated,service_role;
create policy own_binding on public.sync_accounts for select to authenticated using(owner_id=(select auth.uid()));

alter table public.projects add column synced_at timestamptz;
alter table public.bids add column synced_at timestamptz, add column bid_status text,
 add column comment text, add column is_winner boolean;
alter table public.jobs add column processed integer not null default 0,
 add column skipped integer not null default 0;
create index latest_poll on public.jobs(owner_id,created_at desc) where kind='poll';
create index own_bid_list on public.bids(owner_id,placed_at desc,id) where competitor_id is null;
create index competitor_list on public.competitors(owner_id,name,id);
create index project_list on public.projects(owner_id,created_at desc,id);
alter table public.monitoring add constraint valid_categories check (
 cardinality(categories)<=100 and (cardinality(categories)=0 or
 (array_ndims(categories)=1 and array_position(categories,null) is null and 0<all(categories))));
-- Keep the clock, owner and generated ID under database control.
revoke insert on public.monitoring from authenticated;
grant insert(enabled,categories,interval_seconds) on public.monitoring to authenticated;

-- Never run overlapping syncs for a tenant. Serialize manual and cron requests.
create function public.enqueue_poll(account uuid, manual boolean) returns uuid
language plpgsql security invoker set search_path='' as $$
declare settings public.monitoring; latest public.jobs; result uuid;
begin
 perform pg_advisory_xact_lock(hashtextextended(account::text,0));
 if not exists(select from public.sync_accounts where owner_id=account and (not manual or manual_allowed))
 then return null; end if;
 select * into settings from public.monitoring where owner_id=account;
 if not manual and not coalesce(settings.enabled,false) then return null; end if;
 select * into latest from public.jobs where owner_id=account and kind='poll' order by created_at desc limit 1;
 if latest.status in ('queued','running') or latest.created_at>now()-make_interval(secs=>case when manual then 60 else settings.interval_seconds end)
 then return null; end if;
 insert into public.jobs(owner_id,kind,dedupe_key,payload)
 values(account,'poll','poll:'||gen_random_uuid(),jsonb_build_object('manual',manual,
 'categories',coalesce(settings.categories,'{}'::bigint[]))) returning id into result;
 return result;
end $$;

create function public.request_sync() returns uuid language sql security definer set search_path='' as $$
 select public.enqueue_poll(auth.uid(),true)
$$;

-- Only register with Supabase Cron after shadow-mode approval.
create function public.schedule_polls() returns void language plpgsql security definer set search_path='' as $$
begin
 perform public.enqueue_poll(m.owner_id,false) from public.monitoring m
 join public.sync_accounts s using(owner_id) where m.enabled order by m.owner_id;
end $$;

-- Replace only the claim implementation. Leave future job kinds and unbound users alone.
create or replace function public.claim_job() returns setof public.jobs
language sql security invoker set search_path='' as $$
 update public.jobs set status='failed',error_code='lease_expired',completed_at=now(),lease_until=null
 where kind='poll' and status='running' and lease_until<=now() and attempts>=3;
 update public.jobs set status='running',attempts=attempts+1,lease_until=now()+interval '5 minutes',error_code=null
 where id=(select j.id from public.jobs j join public.sync_accounts s using(owner_id)
 where kind='poll' and attempts<3 and ((status='queued' and run_at<=now()) or
 (status='running' and lease_until<=now()))
 order by run_at,j.id limit 1 for update of j skip locked) returning *
$$;

create function public.retry_poll(job_id uuid, attempt integer, delay_seconds integer) returns boolean
language plpgsql security invoker set search_path='' as $$
begin
 update public.jobs set status='queued',lease_until=null,error_code='transient',
 run_at=clock_timestamp()+make_interval(secs=>greatest(5,least(delay_seconds,3600)))
 where id=job_id and kind='poll' and attempts=attempt and attempt<3 and status='running'
 and lease_until>clock_timestamp();
 return found;
end $$;

-- Commit each API page and its resume point together. Never accept owner_id from a row.
create function public.save_page(job_id uuid, attempt integer, account_id bigint,
 records jsonb, checkpoint jsonb, omitted integer) returns boolean
language plpgsql security invoker set search_path='' as $$
declare tenant uuid; item jsonb; client uuid; project uuid; competitor uuid;
begin
 select j.owner_id into tenant from public.jobs j join public.sync_accounts s using(owner_id)
 where j.id=job_id and j.kind='poll' and j.status='running' and j.attempts=attempt
 and j.lease_until>clock_timestamp() and s.freelancer_id=account_id for update of j;
 if not found then return false; end if;
 for item in select * from jsonb_array_elements(records) loop
  client:=null;
  if item->>'client_id' is not null then
   insert into public.clients as c(owner_id,external_id,name)
    values(tenant,(item->>'client_id')::bigint,item->>'client_name')
    on conflict(owner_id,external_id) do update set name=excluded.name returning id into client;
  end if;
  if item->>'title' is not null then
   insert into public.projects as p(owner_id,external_id,title,description,client_id,published_at,budget,currency,synced_at)
    values(tenant,(item->>'project_id')::bigint,item->>'title',item->>'description',client,
    (item->>'published_at')::timestamptz,(item->>'budget')::numeric,item->>'currency',now())
   on conflict(owner_id,external_id) do update set
    title=case when item ? 'bid_id' then p.title else excluded.title end,
    description=coalesce(excluded.description,p.description),client_id=coalesce(excluded.client_id,p.client_id),
    published_at=coalesce(excluded.published_at,p.published_at),budget=coalesce(excluded.budget,p.budget),
    currency=coalesce(excluded.currency,p.currency),synced_at=now()
   returning id into project;
  else
   select id into strict project from public.projects where owner_id=tenant and external_id=(item->>'project_id')::bigint;
  end if;
  if item ? 'bid_id' then
   competitor:=null;
   if item->>'competitor_id' is not null then
    insert into public.competitors(owner_id,external_id,name)
    values(tenant,(item->>'competitor_id')::bigint,item->>'competitor_name')
    on conflict(owner_id,external_id) do update set name=excluded.name returning id into competitor;
   end if;
   insert into public.bids as b(owner_id,external_id,project_id,competitor_id,price,currency,days,placed_at,bid_status,comment,is_winner,synced_at)
    values(tenant,(item->>'bid_id')::bigint,project,competitor,(item->>'price')::numeric,
    item->>'bid_currency',(item->>'days')::integer,(item->>'placed_at')::timestamptz,
    item->>'status',item->>'comment',(item->>'is_winner')::boolean,now())
    on conflict(owner_id,external_id) do update set price=coalesce(excluded.price,b.price),
    currency=coalesce(excluded.currency,b.currency),days=coalesce(excluded.days,b.days),
    placed_at=coalesce(excluded.placed_at,b.placed_at),bid_status=coalesce(excluded.bid_status,b.bid_status),
    comment=coalesce(excluded.comment,b.comment),is_winner=coalesce(excluded.is_winner,b.is_winner),synced_at=now()
    where b.project_id=excluded.project_id and b.competitor_id is not distinct from excluded.competitor_id;
   if not found then raise exception 'bid identity mismatch'; end if;
  end if;
 end loop;
 update public.jobs set payload=jsonb_set(payload,'{cursor}',checkpoint),
 processed=processed+jsonb_array_length(records), skipped=skipped+omitted,
 lease_until=clock_timestamp()+interval '5 minutes' where id=job_id and lease_until>clock_timestamp();
 if not found then raise exception 'expired lease'; end if;
 return true;
end $$;
revoke execute on function public.enqueue_poll(uuid,boolean),public.schedule_polls(),public.request_sync(),
 public.retry_poll(uuid,integer,integer),public.save_page(uuid,integer,bigint,jsonb,jsonb,integer)
 from public,anon,authenticated;
grant execute on function public.request_sync() to authenticated;
grant execute on function public.retry_poll(uuid,integer,integer),public.save_page(uuid,integer,bigint,jsonb,jsonb,integer)
 to service_role;
-- Record previous values only on substantive changes, never on replay.
create table public.bid_history_versions (
 id uuid primary key default gen_random_uuid(),
 owner_id uuid not null,
 bid_id uuid not null,
 replaced_at timestamptz not null default now(),
 previous jsonb not null,
 foreign key(owner_id,bid_id) references public.bids(owner_id,id) on delete cascade
);
create index bid_versions on public.bid_history_versions(owner_id,bid_id,replaced_at);
alter table public.bid_history_versions enable row level security;
revoke all on public.bid_history_versions from public,anon,authenticated;
grant select on public.bid_history_versions to authenticated;
grant insert on public.bid_history_versions to service_role;
create policy own_versions on public.bid_history_versions for select to authenticated using(owner_id=(select auth.uid()));
create function public.record_bid_change() returns trigger language plpgsql security invoker set search_path='' as $$
begin
 if to_jsonb(old)-'synced_at' is distinct from to_jsonb(new)-'synced_at' then
  insert into public.bid_history_versions(owner_id,bid_id,previous) values(old.owner_id,old.id,to_jsonb(old));
 end if;
 return new;
end $$;
revoke execute on function public.record_bid_change() from public,anon,authenticated;
create trigger bid_changed after update on public.bids for each row execute function public.record_bid_change();
commit;
