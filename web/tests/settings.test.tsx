// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Settings } from "../src/Sync";

const db = vi.hoisted(() => ({ rpc: vi.fn(), from: vi.fn() }));
vi.mock("../src/client", () => ({ database: () => db }));
const data = {
	monitor: null,
	binding: null,
	last: null,
	job: null,
	counts: [0, 0, 0],
};
afterEach(cleanup);
test("monitoring is opt-in, validates categories and leaves owner to RLS", async () => {
	const insert = vi.fn(() => ({
		select: () => ({ single: async () => ({ error: null }) }),
	}));
	db.from.mockReturnValue({ insert });
	render(<Settings data={data} reload={vi.fn()} />);
	expect(screen.getByText(/Competitor bid coverage may be incomplete/)).toBeTruthy();
	expect(screen.queryByText(/Sync once/)).toBeNull();
	const enabled = screen.getByRole("checkbox") as HTMLInputElement;
	expect(enabled.checked).toBe(false);
	fireEvent.click(enabled);
	const interval = screen.getByRole("spinbutton") as HTMLInputElement;
	fireEvent.change(interval, { target: { value: "59" } });
	expect(interval.checkValidity()).toBe(false);
	fireEvent.change(interval, { target: { value: "60" } });
	const field = screen.getByLabelText(/Skill IDs/);
	fireEvent.change(field, { target: { value: "-5" } });
	fireEvent.click(screen.getByText("Save preferences"));
	expect(insert).not.toHaveBeenCalled();
	fireEvent.change(field, { target: { value: "86, 89, 86" } });
	fireEvent.click(screen.getByText("Save preferences"));
	await screen.findByText("Monitoring preferences saved.");
	expect(insert).toHaveBeenCalledWith({
		enabled: true,
		categories: [86, 89],
		interval_seconds: 60,
	});
});
test("manual run only calls the authenticated RPC without tenant input", async () => {
	db.rpc.mockResolvedValue({ data: "id", error: null });
	render(
		<Settings
			data={{ ...data, binding: { manual_allowed: true } }}
			reload={vi.fn()}
		/>,
	);
	fireEvent.click(screen.getByText(/Sync once/));
	await screen.findByText("Sync queued.");
	expect(db.rpc).toHaveBeenCalledWith("request_sync");
});
