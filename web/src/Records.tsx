import { useEffect, useState } from "react";
import { database } from "./client";
import { timestamp } from "./Sync";

const size = 15;
type Row = {
	id: string;
	external_id: number;
	title?: string;
	name?: string;
	description?: string;
	budget?: number;
	currency?: string;
	price?: number;
	days?: number;
	placed_at?: string;
	published_at?: string;
	bid_status?: string;
	comment?: string;
	synced_at?: string;
	projects?: { title: string };
	clients?: { name: string };
	bids?: { count: number }[];
};
export function Records({ area }: { area: string }) {
	const mine = area === "My Bids";
	const projects = area === "Projects";
	const [search, query] = useState("");
	const [filter, select] = useState(false);
	const [page, go] = useState(0);
	const [result, set] = useState<{ rows: Row[]; count: number }>();
	const [error, fail] = useState(false);
	useEffect(() => {
		let active = true;
		set(undefined);
		fail(false);
		async function fetchRows() {
			const db = database();
			const request = mine
				? db
						.from("bids")
						.select(
							"id,external_id,price,currency,days,placed_at,bid_status,comment,synced_at,projects!inner(title)",
							{ count: "exact" },
						)
						.is("competitor_id", null)
						.order("placed_at", { ascending: false, nullsFirst: false })
				: projects
					? db
							.from("projects")
							.select(
								"id,external_id,title,description,budget,currency,published_at,synced_at,clients(name)",
								{ count: "exact" },
							)
							.order("created_at", { ascending: false })
					: db
							.from("competitors")
							.select("id,external_id,name,bids(count)", { count: "exact" })
							.order("name");
			if (search.trim())
				request.ilike(
					mine ? "projects.title" : projects ? "title" : "name",
					`%${search.trim()}%`,
				);
			if (filter) request.not(projects ? "budget" : "price", "is", null);
			const { data, count, error } = await request
				.order("id")
				.range(page * size, (page + 1) * size - 1);
			if (!active) return;
			if (error) fail(true);
			else set({ rows: data as unknown as Row[], count: count ?? 0 });
		}
		const timer = setTimeout(
			() =>
				fetchRows().catch(() => {
					if (active) fail(true);
				}),
			200,
		);
		return () => {
			active = false;
			clearTimeout(timer);
		};
	}, [mine, projects, search, filter, page]);
	return (
		<>
			<div className="flex items-center flex-wrap gap-4 mb-5">
				<input
					type="search"
					placeholder={
						mine
							? "Search by project title"
							: projects
								? "Search projects"
								: "Search competitors"
					}
					aria-label="Search"
					value={search}
					onChange={(e) => {
						query(e.target.value);
						go(0);
					}}
				/>
				{(mine || projects) && (
					<label>
						<input
							type="checkbox"
							checked={filter}
							onChange={(e) => {
								select(e.target.checked);
								go(0);
							}}
						/>{" "}
						{mine ? "With price" : "With budget"}
					</label>
				)}
			</div>
			{error ? (
				<p role="alert">
					Could not load records.{" "}
					<button type="button" onClick={() => location.reload()}>
						Retry
					</button>
				</p>
			) : !result ? (
				<p>Loading…</p>
			) : (
				<>
					{!result.rows.length && (
						<p className="card">
							{search || filter
								? "No matches. Try a broader search."
								: "No records yet. Check sync status in Settings."}
						</p>
					)}
					<div className="grid gap-3">
						{result.rows.map((row) => (
							<article className="card" key={row.id}>
								<small>
									#{row.external_id}{" "}
									{(row.placed_at || row.published_at) && "· "}
									{timestamp(row.placed_at ?? row.published_at ?? null)}
								</small>
								<h4>{row.title ?? row.projects?.title ?? row.name}</h4>
								{row.clients && <p>{row.clients.name}</p>}
								{(row.description || row.comment) && (
									<details>
										<summary>
											{mine ? "Proposal text" : "Project details"}
										</summary>
										<p className="whitespace-pre-line">
											{row.description ?? row.comment}
										</p>
									</details>
								)}
								{row.bids && <p>{row.bids[0]?.count} visible bids</p>}
								<p>
									{row.bid_status} {row.days != null && `· ${row.days} days`}{" "}
									{row.price ?? row.budget} {row.currency}
								</p>
								{row.synced_at && (
									<small>Synced {timestamp(row.synced_at)}</small>
								)}
							</article>
						))}
					</div>
					<div className="flex items-center gap-4 mt-5">
						<button disabled={!page} type="button" onClick={() => go(page - 1)}>
							← Previous
						</button>
						<span>
							{page + 1} / {Math.max(1, Math.ceil(result.count / size))} ·{" "}
							{result.count} total
						</span>
						<button
							type="button"
							disabled={(page + 1) * size >= result.count}
							onClick={() => go(page + 1)}
						>
							Next →
						</button>
					</div>
				</>
			)}
		</>
	);
}
