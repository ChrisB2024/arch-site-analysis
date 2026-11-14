"use client";

import { useEffect, useState } from "react";

import { api, FINAL, message, post, type Project, type Run, type Usage } from "./api";
import { acres, areaM2, fileStem, type Point, sqft } from "./geo";

const FORMATS = [
  { id: "dxf", label: "DXF drawing", hint: "2D plan for AutoCAD or Rhino" },
  { id: "3dm", label: "3D Rhino model", hint: "Buildings on the terrain" },
];
// What a student reads when a run fails (spec P5): what happened, and what to do next.
const FAILURES: Record<string, string> = {
  data_unavailable: "We don't have the data this site needs yet.",
  timeout: "This took too long and was stopped. Try a smaller site.",
  worker_lost: "The run was interrupted on our side.",
};
const LAYER_NAMES: Record<string, string> = {
  parcels: "parcels",
  roads: "roads",
  dem: "terrain",
  buildings: "buildings",
};

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const describe = (run: Run) =>
  `${run.formats.map((f) => f.toUpperCase()).join(" + ")} · ${run.unit === "ft" ? "feet" : "meters"}`;

function Downloads({ run, project }: { run: Run; project: Project }) {
  const stem = fileStem(project.name);
  return (
    <div className="downloads">
      {run.artifacts.map((file) => (
        <a
          key={file.kind}
          className="button download"
          href={`/api${file.url}`}
          download={`${stem}-${run.unit}.${file.kind}`}
        >
          <span>Download {file.kind.toUpperCase()}</span>
          <span className="hint">{Math.max(1, Math.round(file.bytes / 1024))} KB</span>
        </a>
      ))}
    </div>
  );
}

function Latest({
  run,
  project,
  busy,
  onRetry,
}: {
  run: Run;
  project: Project;
  busy: boolean;
  onRetry: () => void;
}) {
  if (run.status === "queued" || run.status === "running") {
    return (
      <div className="run" aria-live="polite">
        <p>
          <strong>
            {run.status === "queued" ? "Waiting to start…" : "Building your site model…"}
          </strong>
        </p>
        <progress max={100} value={run.status === "queued" ? undefined : run.progress} />
        <p className="hint">Usually under a minute. You can leave this page; it keeps going.</p>
      </div>
    );
  }
  if (run.status === "failed") {
    return (
      <div className="run failed" aria-live="polite">
        <p>
          <strong>That didn&apos;t work.</strong>{" "}
          {FAILURES[run.error_code ?? ""] ?? "Something went wrong on our side."}
        </p>
        <p className="hint">Failed runs are free: this one didn&apos;t use a credit.</p>
        <button className="button" disabled={busy} onClick={onRetry}>
          Try again
        </button>
      </div>
    );
  }
  if (run.status === "expired") {
    return (
      <div className="run">
        <p className="muted">
          These files were deleted after 30 days. Generate them again to download.
        </p>
      </div>
    );
  }
  return (
    <div className="run ready" aria-live="polite">
      <p>
        <strong>Your files are ready.</strong>{" "}
        <span className="hint">
          {describe(run)} · {when(run.created_at)}
        </span>
      </p>
      <Downloads run={run} project={project} />
      {run.missing.length > 0 && (
        <p className="warn">
          Not included, because there is no data for it here:{" "}
          {run.missing.map((m) => LAYER_NAMES[m.layer] ?? m.layer).join(", ")}.
        </p>
      )}
      <details>
        <summary>Data credits</summary>
        <p className="hint">Also printed in each file, as the license requires.</p>
        <ul className="credits">
          {run.sources.map((source) => (
            <li key={source.id}>
              {source.attribution} <span className="hint">({source.license})</span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function Explainer({ unit, withLot }: { unit: "ft" | "m"; withLot: boolean }) {
  const contours = unit === "ft" ? "every 2 ft" : "every 1 m";
  return (
    <details className="explainer">
      <summary>What&apos;s in the files</summary>
      <ul>
        <li>
          <strong>Units</strong> are the ones you pick ({unit === "ft" ? "feet" : "meters"}),
          set in the file.
        </li>
        <li>
          <strong>0,0 is the middle of your site</strong>, so the drawing opens near the origin.
          Heights are real elevations above sea level, so contours read true heights. The
          real-world position is written on the <code>META-ORIGIN</code> layer (
          <code>Meta::Origin</code> in the 3DM, switched off until you need it).
        </li>
        {withLot && (
          <li>
            <strong>Your lot</strong> is on its own layer: <code>SITE-LOT</code> in the DXF,{" "}
            <code>Site::Lot</code> in the 3DM. The origin is the middle of your lot.
          </li>
        )}
        <li>
          <strong>DXF</strong>: site outline, building footprints, road edges and centerlines,
          rail lines, footpaths and sidewalks, parcels with block/lot labels, and contours{" "}
          {contours} (bolder every 5th), each on its own named layer.
        </li>
        <li>
          <strong>3DM</strong>: the same linework laid on a terrain mesh, plus buildings as
          solids standing on it. Buildings without a measured height are on their own layer,{" "}
          <code>Massing (estimated)</code>. Block/lot labels and the full data credits are on
          layers switched off when the file opens: turn on <code>Parcels::Labels</code> to see
          the lot numbers.
        </li>
        <li>
          <strong>Empty layers for your site visit</strong>: activity, attitudes, sensory and
          utilities. Draw your observations there.
        </li>
      </ul>
    </details>
  );
}

type Props = {
  project: Project;
  usage: Usage | null;
  onUsageChanged: () => void;
  onDelete: () => Promise<void>;
};

export default function SitePanel({ project, usage, onUsageChanged, onDelete }: Props) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [formats, setFormats] = useState<string[]>(["dxf", "3dm"]);
  const [unit, setUnit] = useState<"ft" | "m">("ft");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api<Run[]>(`/projects/${project.id}/runs`)
      .then((found) => !cancelled && setRuns(found))
      .catch((caught) => !cancelled && setError(message(caught)));
    return () => {
      cancelled = true;
    };
  }, [project.id]);

  // Follow the newest run until it finishes.
  const latest = runs?.[0] ?? null;
  const latestId = latest?.id;
  const active = latest !== null && !FINAL.includes(latest.status);
  useEffect(() => {
    if (!latestId || !active) return;
    const timer = window.setInterval(() => {
      api<Run>(`/runs/${latestId}`)
        .then((run) => {
          setRuns((all) => (all ? all.map((r) => (r.id === run.id ? run : r)) : all));
          if (FINAL.includes(run.status)) onUsageChanged();
        })
        .catch(() => {});
    }, 1500);
    return () => window.clearInterval(timer);
  }, [latestId, active, onUsageChanged]);

  async function start(path: string, body?: unknown) {
    setBusy(true);
    setError("");
    try {
      const { run_id } = await post<{ run_id: string }>(path, body, {
        "Idempotency-Key": crypto.randomUUID(),
      });
      const run = await api<Run>(`/runs/${run_id}`);
      setRuns((all) => [run, ...(all ?? []).filter((r) => r.id !== run.id)]);
      onUsageChanged();
    } catch (caught) {
      setError(message(caught));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await onDelete();
    } catch (caught) {
      setError(message(caught));
      setBusy(false);
    }
  }

  const lotM2 = project.site
    ? areaM2(project.site.coordinates[0].slice(0, -1) as Point[])
    : null;
  const outOfRuns = usage !== null && usage.runs_left === 0;
  const resets = usage ? day(usage.period_end) : "";
  const sameAsReady =
    latest !== null &&
    (latest.status === "succeeded" || latest.status === "partial") &&
    latest.unit === unit &&
    [...latest.formats].sort().join() === [...formats].sort().join();
  const earlier = (runs ?? []).slice(1);

  return (
    <>
      <section className="panel-section site-head">
        <div className="row spread top">
          <div>
            <h2>{project.name}</h2>
            <p className="hint">
              {lotM2 !== null
                ? `${sqft(lotM2)} sq ft lot in ${acres(project.area_km2 * 1e6)} acres`
                : `${acres(project.area_km2 * 1e6)} acres`}{" "}
              · saved {day(project.created_at)}
            </p>
          </div>
          {!confirming && (
            <button className="link danger" onClick={() => setConfirming(true)}>
              Delete
            </button>
          )}
        </div>
        {confirming && (
          <div className="confirm" role="alertdialog" aria-label="Delete this site?">
            <p>Delete this site and all its files? This can&apos;t be undone.</p>
            <div className="row">
              <button className="button danger" disabled={busy} onClick={remove}>
                Delete site
              </button>
              <button className="button" onClick={() => setConfirming(false)}>
                Keep it
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="panel-section">
        <h3>Get the files</h3>
        <div className="formats" role="group" aria-label="Files">
          {FORMATS.map((format) => {
            const on = formats.includes(format.id);
            return (
              <label key={format.id} className={on ? "format on" : "format"}>
                <input
                  type="checkbox"
                  checked={on}
                  onChange={(e) =>
                    setFormats(
                      e.target.checked
                        ? [...formats, format.id]
                        : formats.filter((f) => f !== format.id),
                    )
                  }
                />
                <strong>{format.label}</strong>
                <span className="hint">{format.hint}</span>
              </label>
            );
          })}
        </div>
        <div className="segmented" role="radiogroup" aria-label="Units">
          {(["ft", "m"] as const).map((u) => (
            <button
              key={u}
              type="button"
              role="radio"
              aria-checked={unit === u}
              className={unit === u ? "on" : ""}
              onClick={() => setUnit(u)}
            >
              {u === "ft" ? "Feet" : "Meters"}
            </button>
          ))}
        </div>
        <button
          className="button primary"
          disabled={busy || active || formats.length === 0 || outOfRuns}
          onClick={() => start(`/projects/${project.id}/runs`, { formats, unit })}
        >
          {active ? "Working…" : busy ? "Starting…" : "Generate files"}
        </button>
        <p className="hint">
          {formats.length === 0
            ? "Pick at least one file."
            : outOfRuns
              ? `You've used this month's ${usage?.runs_limit} runs. They reset on ${resets}.`
              : sameAsReady
                ? "You already have these files below. Generating again uses a run."
                : usage
                  ? `Uses 1 of your ${usage.runs_left} runs left this month (resets ${resets}). Failed runs are free.`
                  : ""}
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {runs === null && !error && <p className="hint">Loading your files…</p>}
        {latest && (
          <Latest
            run={latest}
            project={project}
            busy={busy}
            onRetry={() => start(`/runs/${latest.id}/retry`)}
          />
        )}
      </section>

      {earlier.length > 0 && (
        <section className="panel-section">
          <h3>Earlier runs</h3>
          <ul className="history">
            {earlier.map((run) => (
              <li key={run.id}>
                <div className="row spread">
                  <span>{when(run.created_at)}</span>
                  <span className={`chip ${run.status}`}>{run.status}</span>
                </div>
                <span className="hint">{describe(run)}</span>
                {run.artifacts.length > 0 && (
                  <div className="row wrap">
                    {run.artifacts.map((file) => (
                      <a
                        key={file.kind}
                        className="link"
                        href={`/api${file.url}`}
                        download={`${fileStem(project.name)}-${run.unit}.${file.kind}`}
                      >
                        {file.kind.toUpperCase()}
                      </a>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel-section">
        <Explainer unit={latest?.unit ?? unit} withLot={project.site !== null} />
      </section>
    </>
  );
}
