import {
	ArrowRight,
	ArrowUpRight,
	Check,
	ChevronRight,
	Database,
	Menu,
	Orbit,
	Radio,
	X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { pages, resolvePage } from "./pages";

function Navigation({ close }: { close: () => void }) {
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
						FN
					</div>
					<div>
						Freelancehunt
						<p className="text-xs text-gray-400">Personal workspace</p>
					</div>
				</div>
			</div>
		</>
	);
}

function Dashboard() {
	return (
		<>
			<section className="hero">
				<div className="relative z-10">
					<h3 className="flex items-center gap-2">
						<Radio size={16} /> Monitoring offline
					</h3>
					<h2>Your project radar</h2>
					<p>
						Connect your workspace to start tracking
						<br /> Freelancehunt projects and bids.
					</p>
					<a className="button" href="#/settings">
						View connections <ArrowRight size={16} />
					</a>
				</div>
			</section>
			<div className="grid gap-4 sm:grid-cols-3 my-6">
				{[1, 2, 7].map((id, i) => {
					const { Icon, href } = pages[id];
					return (
						<a className="card" key={href} href={href}>
							<div className="flex items-center gap-3">
								<b>
									<Icon size={19} />
								</b>
								{["New projects", "Active bids", "Win rate"][i]}
								<ArrowUpRight className="ml-auto" size={17} />
							</div>
							<strong>—</strong>
							<small>Awaiting first sync</small>
						</a>
					);
				})}
			</div>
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

function Connections() {
	const url = import.meta.env.VITE_SUPABASE_URL;
	const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;
	const [status, setStatus] = useState(
		url && key ? "Configured · untested" : "Not configured",
	);
	async function probe() {
		setStatus("Checking…");
		try {
			const response = await fetch(new URL("/auth/v1/settings", url), {
				headers: { apikey: key },
				signal: AbortSignal.timeout(5000),
			});
			if (!response.ok || !(await response.json()).external) throw Error();
			setStatus("Auth reachable");
		} catch {
			setStatus("Connection failed");
		}
	}
	return (
		<div className="card">
			<h4 className="flex items-center gap-2">
				<Database size={18} />
				Supabase
			</h4>
			<p className="my-3" aria-live="polite">
				{status}
			</p>
			{url && key ? (
				<button
					type="button"
					className="button"
					disabled={status === "Checking…"}
					onClick={probe}
				>
					Check connection <Check size={16} />
				</button>
			) : (
				<p>
					Set the public URL and publishable key in web/.env.local and restart
					Vite.
				</p>
			)}
		</div>
	);
}

export function App() {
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
				<Navigation close={() => toggle(false)} />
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
						Local mode
					</span>
				</header>
				<div className="max-w-6xl mx-auto px-5 lg:px-10 pb-12">
					<h1>{page.name}</h1>
					{page === pages[0] ? (
						<Dashboard />
					) : page === pages[8] ? (
						<Connections />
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
