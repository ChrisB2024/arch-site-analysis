# Working agreements for this repo

- **The spec is the contract:** `docs/specs/00-v1-spec.md`.
  - Change the spec first when behavior changes, then regenerate the PDF (`make spec-pdf`).
  - Unresolved decisions go in §16 Open questions, never filled with a guess.
- **Phases gate work (spec §14).** Don't start the next phase until the current phase's tests pass.
- **Learning-first ownership (spec §15).** Chris implements these himself:
  - polygon validation + area
  - the run transition function
  - the quota hold transaction
  - worker claim/heartbeat/commit
  - pipeline orchestration
  - the diagram rules (M5, spec §5.7)

  For those, scaffold signatures, TODOs and failing tests; don't write the logic. Before merging anything, Chris explains the code back.
- **Invariants and impossible states** (spec §3, §4.2) are enforced by structure (DB constraints, required arguments, conditional updates), not by remembering to check.
- **Gates:** `make check` must pass locally before a PR. CI runs the same checks plus the Docker stack.
- **Pinning:** Python via `uv.lock`, JS via `pnpm-lock.yaml` (exact versions in package.json), Docker images by digest, GitHub Actions by commit SHA.
- **Next.js:** this version differs from older training data. Read `apps/web/AGENTS.md` and `apps/web/node_modules/next/dist/docs/` before writing Next.js code.
