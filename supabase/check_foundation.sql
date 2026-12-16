-- Run before Phase 2 in the SQL editor. An empty result means these checks passed.
with expected(tbl,fields) as (values
 ('analyses', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, model:text!, result:jsonb!, project_id:uuid!'),
 ('attachments', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, object_path:text!, mime_type:text, project_id:uuid!'),
 ('bids', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, external_id:bigint, price:numeric(16,2), currency:text, days:integer, placed_at:timestamp with time zone, draft_id:uuid, project_id:uuid!, competitor_id:uuid'),
 ('clients', 'id:uuid!, owner_id:uuid!, external_id:bigint!, name:text!, created_at:timestamp with time zone!'),
 ('competitors', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, external_id:bigint!, name:text!'),
 ('contacts', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, kind:text!, value:text!, source:text!, project_id:uuid!, document_id:uuid'),
 ('documents', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, body:text!, method:text!, attachment_id:uuid!'),
 ('drafts', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, strategy:text, message:text!, price:numeric(16,2), currency:text, days:integer, project_id:uuid!'),
 ('jobs', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, kind:text!, payload:jsonb!, dedupe_key:text!, status:text!, run_at:timestamp with time zone!, lease_until:timestamp with time zone, attempts:integer!, error_code:text, completed_at:timestamp with time zone'),
 ('monitoring', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, enabled:boolean!, categories:bigint[]!, interval_seconds:integer!'),
 ('outcomes', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, state:text!, occurred_at:timestamp with time zone!, bid_id:uuid!'),
 ('projects', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, external_id:bigint!, title:text!, description:text, published_at:timestamp with time zone, budget:numeric(16,2), currency:text, client_id:uuid'),
 ('submissions', 'id:uuid!, owner_id:uuid!, created_at:timestamp with time zone!, approved_at:timestamp with time zone!, approved_by:uuid!, status:text!, draft_id:uuid!')
), actual as (
select c.relname::text as tbl,string_agg(a.attname||':'||format_type(a.atttypid,a.atttypmod)||
 case when a.attnotnull then '!' else '' end, ', ' order by a.attnum) as fields,
 c.relrowsecurity as secured
 from pg_class c join pg_attribute a on a.attrelid=c.oid
 where c.relnamespace='public'::regnamespace and c.relkind='r' and a.attnum>0 and not a.attisdropped
 group by c.relname,c.relrowsecurity
)
select e.tbl as mismatch from expected e left join actual a using(tbl)
 where a.fields is distinct from e.fields or not a.secured
 or not exists(select from pg_policies p where p.schemaname='public' and p.tablename=e.tbl
 and p.policyname='read_own' and p.cmd='SELECT' and p.qual like '%owner_id%' and p.qual like '%auth.uid()%')
union all select 'private project-files' where not exists
 (select from storage.buckets where id='project-files' and public=false)
union all select 'storage policy' where not exists
 (select from pg_policies where schemaname='storage' and tablename='objects' and policyname='ninja_file_read')
union all select signature from (values ('public.claim_job()'),('public.finish_job(uuid,integer,text)')) r(signature)
 where to_regprocedure(signature) is null or has_function_privilege('authenticated',to_regprocedure(signature),'execute')
 or has_function_privilege('anon',to_regprocedure(signature),'execute')
 or not has_function_privilege('service_role',to_regprocedure(signature),'execute');
