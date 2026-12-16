import { readFileSync } from "node:fs";
import { PGlite } from "@electric-sql/pglite";
import { expect, test } from "vitest";

test("tenant boundaries, read-only bids, private objects and exclusive leases", async () => {
	const db = new PGlite();
	const a = "00000000-0000-4000-8000-000000000001";
	const b = "00000000-0000-4000-8000-000000000002";
	await db.exec(`create role authenticated; create role anon; create role service_role bypassrls;
 create schema auth; create schema storage;
 create table auth.users(id uuid primary key);
 insert into auth.users values ('${a}'),('${b}');
 create function auth.uid() returns uuid language sql as $$ select current_setting('test.uid')::uuid $$;
 create table storage.buckets(id text,name text,public boolean);
 create table storage.objects(bucket_id text,name text);
 alter table storage.objects enable row level security;
 grant usage on schema auth,storage to authenticated;
 grant select on storage.objects to authenticated;`);
	await db.exec(
		readFileSync("../supabase/migrations/202612160001_foundation.sql", "utf8"),
	);
	await db.exec(`insert into projects(owner_id,id,external_id,title) values ('${a}','${a}',1,'A'),('${b}','${b}',1,'B');
 insert into storage.objects values ('project-files','${a}/a'),('project-files','${b}/b');
 insert into jobs(owner_id,kind,dedupe_key) values ('${a}','poll','1');`);
	await expect(
		db.exec(`insert into bids(owner_id,project_id) values ('${a}','${b}')`),
	).rejects.toThrow(/foreign key/);
	await db.exec(
		`set role authenticated; set test.uid='${a}'; insert into monitoring(enabled) values(true)`,
	);
	expect((await db.query("select title from projects")).rows).toEqual([
		{ title: "A" },
	]);
	expect((await db.query("select name from storage.objects")).rows).toEqual([
		{ name: `${a}/a` },
	]);
	await expect(
		db.exec(`insert into monitoring(owner_id) values ('${b}')`),
	).rejects.toThrow(/row-level/);
	await expect(db.exec("delete from submissions")).rejects.toThrow(
		/permission/,
	);
	await expect(db.exec("select * from claim_job()")).rejects.toThrow(
		/permission/,
	);
	await db.exec("set role service_role");
	expect((await db.query("select status from claim_job()")).rows).toEqual([
		{ status: "running" },
	]);
	expect((await db.query("select * from claim_job()")).rows).toHaveLength(0);
	expect(
		(await db.query("select * from finish_job((select id from jobs),2)")).rows,
	).toHaveLength(0);
	expect(
		(await db.query("select status from finish_job((select id from jobs),1)"))
			.rows,
	).toEqual([{ status: "completed" }]);
	await db.close();
}, 30000);
