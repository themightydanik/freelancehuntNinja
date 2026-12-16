import { type FormEvent, useEffect, useRef, useState } from "react";
import { database } from "./client";

export function timestamp(value: string | null) {
	return value ? new Date(value).toLocaleString() : "";
}
async function snapshot() {
	const db = database();
	const [monitor, job, binding, success, ...counts] = await Promise.all([
		db
			.from("monitoring")
			.select("id,enabled,categories,interval_seconds")
			.maybeSingle(),
		db
			.from("jobs")
			.select("status,created_at,completed_at,processed,skipped,error_code")
			.eq("kind", "poll")
			.order("created_at", { ascending: false })
			.limit(1)
			.maybeSingle(),
		db.from("sync_accounts").select("manual_allowed").maybeSingle(),
		db
			.from("jobs")
			.select("completed_at")
			.eq("kind", "poll")
			.eq("status", "completed")
			.order("completed_at", { ascending: false })
			.limit(1)
			.maybeSingle(),
		...["projects", "bids", "competitors"].map((table) => {
			const q = db.from(table).select("id", { head: true, count: "exact" });
			return table === "bids" ? q.is("competitor_id", null) : q;
		}),
	]);
	if ([monitor, job, binding, success, ...counts].some((r) => r.error))
		throw Error();
	return {
		monitor: monitor.data,
		job: job.data,
		binding: binding.data,
		last: success.data?.completed_at,
		counts: counts.map((r) => r.count),
	};
}
export type Snapshot = Awaited<ReturnType<typeof snapshot>>;
export function useSync() {
	const [data, set] = useState<Snapshot>();
	const [error, fail] = useState(false);
	const refresh = useRef(() => {});
	useEffect(() => {
		let active = true;
		let timer: number;
		let sequence = 0;
		async function read() {
			const request = ++sequence;
			try {
				const value = await snapshot();
				if (active && sequence === request) {
					set(value);
					fail(false);
				}
			} catch {
				if (active && sequence === request) fail(true);
			} finally {
				if (active && sequence === request)
					timer = window.setTimeout(read, 15000);
			}
		}
		refresh.current = () => {
			clearTimeout(timer);
			read();
		};
		read();
		return () => {
			active = false;
			clearTimeout(timer);
		};
	}, []);
	return { data, error, reload: () => refresh.current() };
}

export function Status({ data }: { data: Snapshot }) {
	const { job, last } = data;
	return (
		<div className="card my-5" aria-live="polite">
			<h4>Shadow sync · {job?.status ?? "No runs yet"}</h4>
			{job && (
				<p>
					Requested {timestamp(job.created_at)} · {job.processed} records
					processed · {job.skipped} skipped{" "}
					{job.error_code && `· ${job.error_code}`}
				</p>
			)}
			<small>
				{last ? `Last completed ${timestamp(last)}` : "No completed sync yet"}
			</small>
			<p className="mt-3 text-sm" role="note">
				Competitor bid coverage may be incomplete. If a non-owned project's bids endpoint returns 404, that page is treated as unavailable—not as zero bids—and counted as skipped.
			</p>
		</div>
	);
}

export function Settings({
	data,
	reload,
}: {
	data: Snapshot;
	reload: () => void;
}) {
	const [busy, setBusy] = useState(false);
	const [message, set] = useState("");
	const { monitor, binding, job } = data;
	async function save(e: FormEvent<HTMLFormElement>) {
		e.preventDefault();
		const form = new FormData(e.currentTarget);
		const input = String(form.get("categories")).trim();
		const categories = [
			...new Set(input ? input.split(/[,\s]+/).map(Number) : []),
		];
		if (
			categories.length > 100 ||
			categories.some((v) => !Number.isSafeInteger(v) || v <= 0)
		) {
			set("Enter up to 100 positive skill IDs.");
			return;
		}
		const values = {
			enabled: form.has("enabled"),
			interval_seconds: Number(form.get("interval")),
			categories,
		};
		setBusy(true);
		try {
			const table = database().from("monitoring");
			const { error } = await (monitor
				? table.update(values).eq("id", monitor.id)
				: table.insert(values)
			)
				.select("enabled")
				.single();
			set(
				error
					? "Settings could not be saved."
					: "Monitoring preferences saved.",
			);
			reload();
		} catch {
			set("Connection failed.");
		} finally {
			setBusy(false);
		}
	}
	async function sync() {
		setBusy(true);
		try {
			const { data: id, error } = await database().rpc("request_sync");
			set(
				error
					? "Request failed."
					: id
						? "Sync queued."
						: "Sync already pending, rate limited or disabled.",
			);
			reload();
		} catch {
			set("Connection failed.");
		} finally {
			setBusy(false);
		}
	}
	return (
		<>
			<form className="card" onSubmit={save}>
				<h4>Project monitoring</h4>
				<p>
					Scheduling requires a linked account and an administrator-enabled Cron
					job.
				</p>
				<label>
					<input
						type="checkbox"
						name="enabled"
						defaultChecked={monitor?.enabled ?? false}
					/>{" "}
					Enable monitoring
				</label>
				<label>
					Skill IDs · separate with commas, leave blank for all
					<input
						name="categories"
						defaultValue={monitor?.categories.join(", ") ?? ""}
					/>
				</label>
				<label>
					Interval in seconds
					<input
						type="number"
						name="interval"
						min="60"
						max="2147483647"
						required
						defaultValue={monitor?.interval_seconds ?? 300}
					/>
				</label>
				<button type="submit" disabled={busy} className="button">
					Save preferences
				</button>
			</form>
			<Status data={data} />
			{binding?.manual_allowed ? (
				<button
					type="button"
					className="button"
					disabled={busy || ["queued", "running"].includes(job?.status)}
					onClick={sync}
				>
					Sync once · read only
				</button>
			) : (
				<p>
					{binding
						? "Manual sync disabled"
						: "Ask your administrator to link your Freelancehunt account."}
				</p>
			)}
			<p role="status" className="mt-3">
				{message}
			</p>
		</>
	);
}
