begin;
create table public.clients (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  external_id bigint not null,
  name text not null,
  created_at timestamptz not null default now(),
  unique(owner_id, external_id), unique(owner_id,id)
);
create table public.projects (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  external_id bigint not null, title text not null, description text,
  published_at timestamptz, budget numeric(16,2), currency text,
  unique(owner_id,external_id),
  client_id uuid,
  foreign key(owner_id,client_id) references public.clients(owner_id,id) on delete cascade
);
create table public.competitors (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  external_id bigint not null, name text not null, unique(owner_id,external_id)
);
create table public.attachments (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  object_path text not null unique, mime_type text,
  check (split_part(object_path,'/',1)=owner_id::text),
  project_id uuid not null,
  foreign key(owner_id,project_id) references public.projects(owner_id,id) on delete cascade
);
create table public.documents (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  body text not null, method text not null,
  attachment_id uuid not null,
  foreign key(owner_id,attachment_id) references public.attachments(owner_id,id) on delete cascade
);
create table public.contacts (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  kind text not null, value text not null, source text not null,
  unique(owner_id, project_id, kind, value),
  project_id uuid not null,
  foreign key(owner_id,project_id) references public.projects(owner_id,id) on delete cascade,
  document_id uuid,
  foreign key(owner_id,document_id) references public.documents(owner_id,id) on delete cascade
);
create table public.analyses (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  model text not null, result jsonb not null,
  project_id uuid not null,
  foreign key(owner_id,project_id) references public.projects(owner_id,id) on delete cascade
);
create table public.drafts (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  strategy text, message text not null, price numeric(16,2) check(price>0),
  currency text, days int check(days>0), unique(owner_id,project_id,id),
  project_id uuid not null,
  foreign key(owner_id,project_id) references public.projects(owner_id,id) on delete cascade
);
create table public.bids (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  external_id bigint, price numeric(16,2), currency text, days int,
  placed_at timestamptz, unique(owner_id,external_id),
  check (competitor_id is null or draft_id is null),
  draft_id uuid, foreign key(owner_id,project_id,draft_id) references public.drafts(owner_id,project_id,id),

  project_id uuid not null,
  foreign key(owner_id,project_id) references public.projects(owner_id,id) on delete cascade,
  competitor_id uuid,
  foreign key(owner_id,competitor_id) references public.competitors(owner_id,id) on delete cascade
);
create table public.submissions (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  approved_at timestamptz not null, approved_by uuid not null check (approved_by=owner_id),
  status text not null check(status in ('approved','accepted','confirmed','failed','unknown')),
  unique(owner_id,draft_id),
  draft_id uuid not null,
  foreign key(owner_id,draft_id) references public.drafts(owner_id,id) on delete cascade
);
create table public.outcomes (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  state text not null, occurred_at timestamptz not null,
  bid_id uuid not null,
  foreign key(owner_id,bid_id) references public.bids(owner_id,id) on delete cascade
);
create table public.monitoring (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  enabled boolean not null default false, categories bigint[] not null default '{}',
  interval_seconds integer not null default 300 check(interval_seconds>=60), unique(owner_id)
);
create table public.jobs (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references auth.users on delete cascade default auth.uid(),
  created_at timestamptz not null default now(),
  unique(owner_id,id),
  kind text not null check(kind in ('poll','analyze','extract','ocr')),
  payload jsonb not null default '{}', dedupe_key text not null,
  unique(owner_id,dedupe_key), status text not null default 'queued'
    check(status in ('queued','running','completed','failed')),
  run_at timestamptz not null default now(), lease_until timestamptz,
  attempts int not null default 0, error_code text, completed_at timestamptz
);
create index project_timeline on public.projects(owner_id,published_at desc);
create index bid_history on public.bids(owner_id,project_id,placed_at);
create index competitor_history on public.bids(owner_id,competitor_id);
create index outcome_history on public.outcomes(owner_id,occurred_at);
create index ready_jobs on public.jobs(run_at) where status='queued';
create index expired_jobs on public.jobs(lease_until) where status='running';

do $$
declare t text;
begin
  foreach t in array array['clients','projects','competitors','attachments','documents','contacts',
    'analyses','drafts','bids','submissions','outcomes','monitoring','jobs'] loop
    execute format('alter table public.%I enable row level security',t);
    execute format('revoke all on public.%I from public, anon, authenticated',t);
    execute format('grant select on public.%I to authenticated',t);
    execute format('grant select, insert, update, delete on public.%I to service_role',t);
    execute format('create policy read_own on public.%I for select to authenticated using (owner_id=(select auth.uid()))',t);
  end loop;
end $$;
grant insert, update(enabled,categories,interval_seconds) on public.monitoring to authenticated;
create policy add_monitor on public.monitoring for insert to authenticated
  with check(owner_id=(select auth.uid()));
create policy change_monitor on public.monitoring for update to authenticated
  using(owner_id=(select auth.uid())) with check(owner_id=(select auth.uid()));

create function public.claim_job() returns setof public.jobs
language sql security invoker set search_path='' as $$
  update public.jobs set status='failed', error_code='lease_expired',
    completed_at=now(), lease_until=null
    where status='running' and lease_until<=now() and attempts>=3;

  update public.jobs set status='running', attempts=attempts+1, lease_until=now()+interval '5 minutes'
  where id=(
    select id from public.jobs where (status='queued' and run_at<=now())
      or (status='running' and lease_until<=now() and attempts<3)
    order by run_at,id limit 1 for update skip locked
  ) returning *
$$;
revoke execute on function public.claim_job() from public,anon,authenticated;
grant execute on function public.claim_job() to service_role;

-- Only the current attempt may finish its lease.
create function public.finish_job(job_id uuid, attempt integer, failure_code text default null)
returns setof public.jobs language sql security invoker set search_path='' as $$
  update public.jobs set status=case when failure_code is null then 'completed' else 'failed' end,
    error_code=failure_code, completed_at=now(), lease_until=null
  where id=job_id and attempts=attempt and status='running' and lease_until>now()
  returning *
$$;
revoke execute on function public.finish_job(uuid,integer,text) from public,anon,authenticated;
grant execute on function public.finish_job(uuid,integer,text) to service_role;

insert into storage.buckets(id,name,public) values ('project-files','project-files',false);
create policy ninja_file_read on storage.objects for select to authenticated
  using(bucket_id='project-files' and split_part(name,'/',1)=(select auth.uid())::text);
commit;
