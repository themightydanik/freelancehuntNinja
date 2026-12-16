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
	await db.exec("reset role");
	await db.exec(
		readFileSync("../supabase/migrations/202612160002_shadow_sync.sql", "utf8"),
	);
	await db.exec(`insert into sync_accounts values ('${a}',44,true);update jobs set created_at=now()-interval '1 hour';
 set role authenticated;set test.uid='${b}';insert into monitoring(interval_seconds) values(60)`);
	const rows = async (sql) => (await db.query(sql)).rows;
	expect(await rows("select enabled from monitoring")).toEqual([
		{ enabled: false },
	]);
	expect(await rows("select request_sync() id")).toEqual([{ id: null }]);
	expect(await rows("select * from sync_accounts")).toEqual([]);
	await expect(
		db.exec("update monitoring set interval_seconds=59"),
	).rejects.toThrow(/constraint/);
	await expect(db.exec("select schedule_polls()")).rejects.toThrow(
		/permission/,
	);
	await expect(
		db.exec("select save_page(null,1,44,'[]','{}',0)"),
	).rejects.toThrow(/permission/);
	await db.exec(`update monitoring set categories='{9}';set test.uid='${a}'`);
	expect(await rows("select categories from monitoring")).toEqual([
		{ categories: [] },
	]);
	const [{ id }] = await rows("select request_sync() id");
	expect(id).toBeTruthy();
	expect(await rows("select request_sync() id")).toEqual([{ id: null }]);
	await db.exec("reset role;select schedule_polls();set role service_role");
	expect(await rows("select attempts from claim_job()")).toEqual([
		{ attempts: 1 },
	]);
	const page = (attempt, records) =>
		rows(
			`select save_page('${id}',${attempt},44,'${JSON.stringify(records)}','{"phase":"detail"}',0) saved`,
		);
	const sample = [
		{
			project_id: 99,
			title: "New",
			client_id: 55,
			client_name: "Buyer",
			description: "Keep",
		},
		{
			project_id: 99,
			bid_id: 2,
			price: 22,
			competitor_id: 12,
			competitor_name: "Developer",
		},
		{ project_id: 99, bid_id: 3, price: 30 },
	];
	await page(1, sample);
	await page(1, sample);
	await db.exec(
		`update jobs set lease_until=now()-interval '1 second' where id='${id}'`,
	);
	expect(await page(1, sample)).toEqual([{ saved: false }]);
	expect(await rows(`select * from finish_job('${id}',1)`)).toEqual([]);
	expect(
		await rows("select attempts,payload->'cursor' cursor from claim_job()"),
	).toEqual([{ attempts: 2, cursor: { phase: "detail" } }]);
	expect(await page(1, sample)).toEqual([{ saved: false }]);
	await page(2, [
		{ project_id: 99, title: "Revised" },
		{ project_id: 99, bid_id: 3, price: 31 },
		{ project_id: 99, bid_id: 3, price: null },
	]);
	expect(
		await rows("select description from projects where external_id=99"),
	).toEqual([{ description: "Keep" }]);
	expect(
		await rows("select price::int from bids order by external_id"),
	).toEqual([{ price: 22 }, { price: 31 }]);
	for (const table of ["competitors", "clients"])
		expect(await rows(`select id from ${table}`)).toHaveLength(1);
	expect(await rows(`select retry_poll('${id}',2,10) ok`)).toEqual([
		{ ok: true },
	]);
	expect(await rows("select * from claim_job()")).toEqual([]);
	await db.exec(
		`update jobs set run_at=now() where id='${id}';select claim_job();update jobs set lease_until=now() where id='${id}';select claim_job()`,
	);
	expect(await rows(`select error_code from jobs where id='${id}'`)).toEqual([
		{ error_code: "lease_expired" },
	]);
	await db.exec(
		`reset role;update jobs set created_at=now()-interval '1 hour';select schedule_polls();select schedule_polls();set role authenticated`,
	);
	expect(await rows("select id from jobs where status='queued'")).toHaveLength(
		1,
	);
	expect(
		await rows("select previous->>'price' price from bid_history_versions"),
	).toEqual([{ price: "30.00" }]);
	await db.exec(`set test.uid='${b}'`);
	for (const table of [
		"bids",
		"clients",
		"competitors",
		"jobs",
		"bid_history_versions",
	])
		expect(await rows(`select * from ${table}`)).toHaveLength(0);
	await db.close();
}, 30000);
