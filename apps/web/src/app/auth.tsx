"use client";

import { type FormEvent, useState } from "react";

import { api, ApiError, message, post, type User } from "./api";

const ERRORS: Record<string, string> = {
  login_bad_credentials: "That email and password don't match.",
  login_user_not_verified: "Verify your email first: open the link we sent you.",
  register_user_already_exists: "That email already has an account. Log in instead.",
};

export default function Auth({
  notice,
  onSignedIn,
}: {
  notice?: string;
  onSignedIn: (user: User) => void;
}) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "signup") await post("/auth/register", { email, password });
      await api("/auth/login", {
        method: "POST",
        body: new URLSearchParams({ username: email, password }),
      });
      onSignedIn(await api<User>("/auth/me"));
    } catch (caught) {
      const code = caught instanceof ApiError ? caught.code : "";
      // A new account that still needs its email verified: say where the link went.
      if (mode === "signup" && code === "login_user_not_verified") {
        setSent(true);
        return;
      }
      setError(ERRORS[code] ?? message(caught));
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <main className="center">
        <div className="card">
          <h1>Check your email</h1>
          <p>We sent a link to {email}. Open it to verify your address, then log in.</p>
          <button
            className="button"
            onClick={() => {
              setSent(false);
              setMode("login");
            }}
          >
            Back to log in
          </button>
        </div>
      </main>
    );
  }

  return (
    <main className="center">
      <form className="card" onSubmit={submit}>
        <div>
          <h1>archiMap</h1>
          <p className="muted">
            Outline your studio site and get a CAD drawing and a 3D model of it, built from
            open data.
          </p>
        </div>
        {notice && <p className="note">{notice}</p>}
        <label>
          Email
          <input
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            required
            minLength={10}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {mode === "signup" && (
            <span className="hint">At least 10 characters, not containing your email name.</span>
          )}
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="button primary" disabled={busy}>
          {busy ? "One moment…" : mode === "login" ? "Log in" : "Create account"}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setMode(mode === "login" ? "signup" : "login");
            setError("");
          }}
        >
          {mode === "login" ? "New here? Create an account" : "Have an account? Log in"}
        </button>
      </form>
    </main>
  );
}
