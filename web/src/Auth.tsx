import type { Session } from "@supabase/supabase-js";
import { Orbit } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { App } from "./App";
import { client, database } from "./client";

const modes = [
	"Sign in",
	"Create account",
	"Reset password",
	"Set new password",
] as const;
function Form({ recovery, done }: { recovery: boolean; done: () => void }) {
	const [mode, change] = useState<number>(recovery ? 3 : 0);
	const [busy, setBusy] = useState(false);
	const [message, notify] = useState("");
	async function submit(e: FormEvent<HTMLFormElement>) {
		e.preventDefault();
		const form = new FormData(e.currentTarget);
		const email = String(form.get("email") ?? "").trim();
		const password = String(form.get("password") ?? "");
		const auth = database().auth;
		setBusy(true);
		notify("");
		try {
			const { error } = await (mode === 0
				? auth.signInWithPassword({ email, password })
				: mode === 1
					? auth.signUp({
							email,
							password,
							options: { emailRedirectTo: location.origin },
						})
					: mode === 2
						? auth.resetPasswordForEmail(email, { redirectTo: location.origin })
						: auth.updateUser({ password }));
			if (error) {
				notify(error.message);
				return;
			}
			if (mode === 3) done();
			else if (mode !== 0) notify("Check your inbox for a confirmation link.");
		} catch {
			notify("Unable to reach authentication service. Try again.");
		} finally {
			setBusy(false);
		}
	}
	return (
		<form className="card w-full max-w-md" onSubmit={submit}>
			<div className="flex items-center gap-2 text-lg font-bold">
				<Orbit /> Ninja
			</div>
			<h1>{modes[mode]}</h1>
			{mode !== 3 && (
				<label>
					Email
					<input name="email" type="email" autoComplete="email" required />
				</label>
			)}
			{mode !== 2 && (
				<label>
					Password
					<input
						name="password"
						type="password"
						autoComplete={mode === 0 ? "current-password" : "new-password"}
						minLength={mode === 0 ? 1 : 6}
						required
					/>
				</label>
			)}
			<button type="submit" className="button" disabled={busy}>
				{busy ? "Working…" : modes[mode]}
			</button>
			<p className="my-4" role="status">
				{message}
			</p>
			{mode !== 3 && (
				<div className="flex justify-between gap-3">
					{modes.slice(0, 3).map(
						(name, i) =>
							mode !== i && (
								<button
									key={name}
									type="button"
									disabled={busy}
									onClick={() => {
										change(i);
										notify("");
									}}
								>
									{name}
								</button>
							),
					)}
				</div>
			)}
		</form>
	);
}

export function Auth() {
	const [session, setSession] = useState<Session | null | undefined>();
	const [recovery, setRecovery] = useState(false);
	const [failed, fail] = useState(false);
	useEffect(() => {
		if (!client) return;
		const { data } = client.auth.onAuthStateChange((event, value) => {
			if (event === "PASSWORD_RECOVERY") setRecovery(true);
			if (!value) setRecovery(false);
			setSession(value);
		});
		const timer = setTimeout(() => fail(true), 12000);
		return () => {
			clearTimeout(timer);
			data.subscription.unsubscribe();
		};
	}, []);
	if (session && !recovery)
		return (
			<App
				key={session.user.id}
				email={session.user.email ?? session.user.id}
			/>
		);
	return (
		<main className="grid min-h-screen place-items-center p-5">
			{!client ? (
				<p>
					Set the Supabase URL and publishable key in web/.env.local and restart
					Vite.
				</p>
			) : session === undefined ? (
				failed ? (
					<button type="button" onClick={() => location.reload()}>
						Session unavailable · Retry
					</button>
				) : (
					<p>Restoring session…</p>
				)
			) : (
				<Form
					key={String(recovery)}
					recovery={recovery}
					done={() => setRecovery(false)}
				/>
			)}
		</main>
	);
}
