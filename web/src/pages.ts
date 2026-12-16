import {
	Building2,
	ChartNoAxesCombined,
	Feather,
	FolderOpen,
	LayoutDashboard,
	ScanSearch,
	Send,
	Settings,
	Users,
} from "lucide-react";
export const pages = (
	[
		["Dashboard", LayoutDashboard, "Workspace overview"],
		[
			"Projects",
			FolderOpen,
			"Review new projects from your monitored categories.",
		],
		["My Bids", Send, "Track proposals, approvals and bid outcomes."],
		["Competitors", Users, "Compare competitors’ pricing and response times."],
		[
			"Contact Intelligence",
			ScanSearch,
			"Review contacts found in project descriptions and files.",
		],
		[
			"Client Intelligence",
			Building2,
			"Explore past projects and client hiring history.",
		],
		[
			"Proposal Studio",
			Feather,
			"Draft proposals and review scope, budget and delivery.",
		],
		[
			"Analytics",
			ChartNoAxesCombined,
			"Measure response rates, wins and revenue.",
		],
		["Settings", Settings, "Manage workspace connections."],
	] as const
).map(([name, Icon, description]) => ({
	name,
	Icon,
	description,
	href: `#/${name.toLowerCase().replaceAll(" ", "-")}`,
}));
export const resolvePage = (hash: string) =>
	pages.find((p) => p.href === hash) ?? pages[0];
