import {
	ArrowRight,
	ArrowUpRight,
	ChevronRight,
	Menu,
	Orbit,
	Radio,
	X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { database } from "./client";
import { pages, resolvePage } from "./pages";
import { Records } from "./Records";
import { Settings, type Snapshot, Status, useSync } from "./Sync";

function Navigation({ close, email }: { close: () => void; email: string }) {
	const [failed, fail] = useState(false);
	async function logout() {
		try {
			const { error } = await database().auth.signOut({ scope: "local" });
			fail(Boolean(error));
		} catch {
			fail(true);
		}
	}
	return (
		<>
			<div className="brand">
				<Orbit size={32} color="#bcf978" />
				Ninja<span>2.0</span>
			</div>
			<nav>
				{pages.map(({ name, Icon, href }, i) => (
					<div key={href}>
						{[0, 3, 6].includes(i) && (
							<h3>
								{i === 0 ? "Workspace" : i === 3 ? "Intelligence" : "Tools"}
							</h3>
						)}
						<a
							href={href}
							aria-current={
								resolvePage(location.hash).href === href ? "page" : undefined
							}
							onClick={close}
						>
							<Icon size={18} />
							{name}
						</a>
					</div>
				))}
			</nav>
			<div className="mt-auto pt-10">
				<div className="flex items-center gap-3 border-t border-white/10 pt-5">
					<div className="rounded-full bg-[#d6efcb] p-2 font-bold text-[#233729]">
						{email.slice(0, 2).toUpperCase()}
					</div>
					<div>
						{email}
						<button
							className="block text-sm text-gray-300"
							type="button"
							onClick={logout}
						>
							Sign out
						</button>
						{failed && <p>Sign out failed.</p>}
					</div>
				</div>
			</div>
		</>
	);
}

function Dashboard({ data }: { data: Snapshot }) {
	return (
		<>
			<section className="hero">
				<div className="relative z-10">
					<h3 className="flex items-center gap-2">
						<Radio size={16} /> Monitoring{" "}
						{data.monitor?.enabled ? "enabled" : "disabled"}
					</h3>
					<h2>Your project radar</h2>
					<p>
						Review your synchronized projects
						<br /> and manage read-only monitoring.
					</p>
					<a className="button" href="#/settings">
						Manage monitoring <ArrowRight size={16} />
					</a>
				</div>
			</section>
			<div className="grid gap-4 sm:grid-cols-3 my-6">
				{[1, 2, 3].map((id, i) => {
					const { Icon, href } = pages[id];
					return (
						<a className="card" key={href} href={href}>
							<div className="flex items-center gap-3">
								<b>
									<Icon size={19} />
								</b>
								{["Projects", "My bids", "Competitors"][i]}
								<ArrowUpRight className="ml-auto" size={17} />
							</div>
							<strong>{data.counts[i]}</strong>
							<small>Total stored</small>
						</a>
					);
				})}
			</div>
			<Status data={data} />
			<h2 className="mb-4 text-xl font-semibold">Quick access</h2>
			<div className="grid gap-4 lg:grid-cols-2">
				{[6, 3, 4, 5].map((id) => {
					const { name, description, href, Icon } = pages[id];
					return (
						<a key={href} className="card flex gap-4 items-center" href={href}>
							<Icon className="shrink-0" size={22} />
							<div>
								<h4>{name}</h4>
								<small>{description}</small>
							</div>
							<ChevronRight size={18} className="ml-auto shrink-0" />
						</a>
					);
				})}
			</div>
		</>
	);
}

function Overview({ settings }: { settings: boolean }) {
	const { data, error, reload } = useSync();
	if (error)
		return (
			<p role="alert">
				Could not load workspace.{" "}
				<button type="button" onClick={reload}>
					Retry
				</button>
			</p>
		);
	if (!data) return <p>Loading workspace…</p>;
	return settings ? (
		<Settings data={data} reload={reload} />
	) : (
		<Dashboard data={data} />
	);
}

export function App({ email }: { email: string }) {
	const [page, setPage] = useState(() => resolvePage(location.hash));
	const [open, toggle] = useState(false);
	useEffect(() => {
		function route() {
			setPage(resolvePage(location.hash));
			toggle(false);
			window.scrollTo(0, 0);
		}
		window.addEventListener("hashchange", route);
		return () => window.removeEventListener("hashchange", route);
	}, []);
	return (
		<>
			<aside className={open ? "shown" : ""}>
				<button
					className="md:hidden absolute right-4 top-8"
					type="button"
					aria-label="Close navigation"
					onClick={() => toggle(false)}
				>
					<X />
				</button>
				<Navigation email={email} close={() => toggle(false)} />
			</aside>
			<main className="md:ml-64">
				<header>
					<button
						className="md:hidden"
						type="button"
						aria-label="Open navigation"
						onClick={() => toggle(true)}
					>
						<Menu />
					</button>
					Workspace <ChevronRight size={14} />
					<span>{page.name}</span>
					<span className="ml-auto hidden sm:flex items-center gap-2">
						<i />
						Shadow mode
					</span>
				</header>
				<div className="max-w-6xl mx-auto px-5 lg:px-10 pb-12">
					<h1>{page.name}</h1>
					{page === pages[0] || page === pages[8] ? (
						<Overview settings={page === pages[8]} />
					) : pages.slice(1, 4).includes(page) ? (
						<Records key={page.name} area={page.name} />
					) : (
						<section className="card">
							<page.Icon size={32} />
							<h2 className="text-xl my-4 font-semibold">Coming soon</h2>
							<p>{page.description}</p>
							<a className="button" href="#/dashboard">
								Back to dashboard <ArrowRight size={16} />
							</a>
						</section>
					)}
				</div>
			</main>
		</>
	);
}
