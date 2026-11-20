"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError, post } from "../api";

// Where the emailed verification link lands: /verify?token=…
export default function Verify() {
  const [state, setState] = useState<"working" | "done" | string>("working");

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token");
    post("/auth/verify", { token: token ?? "" })
      .then(() => setState("done"))
      .catch((error: unknown) =>
        setState(
          error instanceof ApiError && error.code === "verify_user_already_verified"
            ? "done"
            : "This link is invalid or has expired. Sign up again to get a new one.",
        ),
      );
  }, []);

  return (
    <main className="center">
      <div className="card">
        <h1>archiMap</h1>
        {state === "working" && <p>Checking your link…</p>}
        {state === "done" && <p>Your email is verified. You can log in now.</p>}
        {state !== "working" && state !== "done" && <p className="error">{state}</p>}
        {state !== "working" && (
          <Link className="button primary" href="/">
            Go to log in
          </Link>
        )}
      </div>
    </main>
  );
}
