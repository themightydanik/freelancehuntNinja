// @vitest-environment jsdom
import {
	act,
	cleanup,
	fireEvent,
	render,
	screen,
	waitFor,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Auth } from "../src/Auth";

const auth = vi.hoisted(() => ({
	onAuthStateChange: vi.fn(),
	signInWithPassword: vi.fn(),
	signUp: vi.fn(),
	resetPasswordForEmail: vi.fn(),
	updateUser: vi.fn(),
	signOut: vi.fn(),
}));
vi.mock("../src/client", () => ({
	client: { auth },
	database: () => ({ auth }),
}));
const user = { user: { email: "test@example.invalid", id: "alice" } };
function start() {
	location.hash = "#/analytics";
	let event: (type: string, session: typeof user | null) => void;
	auth.onAuthStateChange.mockImplementation((fn) => {
		event = fn;
		return { data: { subscription: { unsubscribe: vi.fn() } } };
	});
	render(<Auth />);
	return (type: string, session: typeof user | null) =>
		act(() => event(type, session));
}
afterEach(cleanup);
test("protected deep link waits for restored session, logout removes workspace", async () => {
	const emit = start();
	expect(screen.queryByRole("navigation")).toBeNull();
	emit("INITIAL_SESSION", user);
	expect(screen.getByText(user.user.email)).toBeTruthy();
	expect(screen.getByRole("heading", { name: "Analytics" })).toBeTruthy();
	auth.signOut.mockResolvedValue({ error: null });
	await act(() => fireEvent.click(screen.getByText("Sign out")));
	expect(auth.signOut).toHaveBeenCalled();
	emit("SIGNED_OUT", null);
	expect(screen.queryByRole("navigation")).toBeNull();
});
test("registration, login errors and password recovery", async () => {
	const emit = start();
	emit("INITIAL_SESSION", null);
	function click(name: string) {
		fireEvent.click(screen.getByRole("button", { name }));
	}
	click("Create account");
	fireEvent.change(screen.getByLabelText("Email"), {
		target: { value: user.user.email },
	});
	fireEvent.change(screen.getByLabelText("Password"), {
		target: { value: "placeholder" },
	});
	auth.signUp.mockResolvedValue({ error: null });
	click("Create account");
	await screen.findByText(/Check your inbox/);
	expect(auth.signUp).toHaveBeenCalled();
	click("Sign in");
	auth.signInWithPassword.mockResolvedValue({
		error: { message: "Invalid login" },
	});
	click("Sign in");
	await screen.findByText("Invalid login");
	expect(screen.queryByRole("navigation")).toBeNull();
	click("Reset password");
	auth.resetPasswordForEmail.mockResolvedValue({ error: null });
	click("Reset password");
	await waitFor(() => expect(auth.resetPasswordForEmail).toHaveBeenCalled());
	emit("PASSWORD_RECOVERY", user);
	expect(screen.queryByRole("navigation")).toBeNull();
	auth.updateUser.mockResolvedValue({ error: null });
	fireEvent.change(screen.getByLabelText("Password"), {
		target: { value: "new-placeholder" },
	});
	click("Set new password");
	await screen.findByRole("navigation");
	expect(auth.updateUser).toHaveBeenCalledWith({ password: "new-placeholder" });
});
