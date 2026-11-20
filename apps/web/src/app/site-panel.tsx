"use client";

import { useEffect, useState } from "react";

import { api, FINAL, message, post, type Project, type Run, type Usage } from "./api";
import { acres, areaM2, fileStem, type Point, sqft } from "./geo";

const FORMATS = [
  { id: "dxf", label: "DXF drawing", hint: "2D plan for AutoCAD or Rhino" },
  { id: "3dm", label: "3D Rhino model", hint: "Buildings on the terrain" },
];
// A diagram comes as a sheet, in any of these (spec §5.7).
const SHEET_FORMATS = ["pdf", "svg", "png"];
const DIAGRAMS: Record<string, string> = { solid_void: "Solid–void" };
const SITE_BASE = "site_base";
// What a student reads when a run fails (spec P5): what happened, and what to do next.
const FAILURES: Record<string, string> = {
  data_unavailable: "We don't have the data this site needs yet.",
  timeout: "This took too long and was stopped. Try a smaller site.",
  write_failed:
    "We couldn't lay out one of the files. A diagram sheet tops out at ARCH E, so a very large or long area may not fit: try a smaller one.",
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
const upper = (formats: string[]) => formats.map((f) => f.toUpperCase()).join(" + ");
const describe = (run: Run) => {
  const cad = run.formats.filter((f) => !SHEET_FORMATS.includes(f));
  const sheets = run.formats.filter((f) => SHEET_FORMATS.includes(f));
  const parts = cad.length > 0 ? [upper(cad)] : [];
  for (const layer of run.layers ?? []) {
    if (layer !== SITE_BASE) parts.push(`${DIAGRAMS[layer] ?? layer} ${upper(sheets)}`);
  }
  return `${parts.join(" · ")} · ${run.unit === "ft" ? "feet" : "meters"}`;
};
// What a file is called on the button, and on disk (named in the browser, spec S4).
const fileLabel = (file: Run["artifacts"][number]) =>
  file.layer === SITE_BASE
    ? file.kind.toUpperCase()
    : `${DIAGRAMS[file.layer] ?? file.layer} ${file.kind.toUpperCase()}`;
const fileName = (project: Project, run: Run, file: Run["artifacts"][number]) =>
  file.layer === SITE_BASE
    ? `${fileStem(project.name)}-${run.unit}.${file.kind}`
    : `${fileStem(project.name)}-${file.layer.replace(/_/g, "-")}-${run.unit}.${file.kind}`;
const fileKey = (file: Run["artifacts"][number]) => `${file.layer}/${file.kind}`;
const same = (a: string[], b: string[]) => [...a].sort().join() === [...b].sort().join();

function Downloads({ run, project }: { run: Run; project: Project }) {
  return (
    <div className="downloads">
      {run.artifacts.map((file) => (
        <a
          key={fileKey(file)}
          className="button download"
          href={`/api${file.url}`}
          download={fileName(project, run, file)}
        >
          <span>Download {fileLabel(file)}</span>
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

function Explainer({
  unit,
  withLot,
  withDiagram,
}: {
  unit: "ft" | "m";
  withLot: boolean;
  withDiagram: boolean;
}) {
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
        {withDiagram && (
          <li>
            <strong>Solid–void sheet</strong>: buildings in black, open ground in white
            {withLot ? ", your lot outlined in red" : ""}. Printed to scale (
            {unit === "ft" ? "1\" = 100'-0\" or smaller" : "1:1000 or smaller"}) on the smallest
            ARCH sheet the area fits, with a scale bar, true north and the data credits. PDF to
            print, SVG to edit in Illustrator (each group is named), PNG to drop in a board.
          </li>
        )}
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
  const [solidVoid, setSolidVoid] = useState(false);
  const [sheetFormats, setSheetFormats] = useState<string[]>(["pdf"]);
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
  // What "Generate" sends: a diagram needs a sheet format, and a sheet format a diagram,
  // or the API refuses the run (spec §8).
  const layers = solidVoid ? ["solid_void"] : [];
  const asked = solidVoid ? [...formats, ...sheetFormats] : formats;
  const nothing = asked.length === 0;
  const noSheet = solidVoid && sheetFormats.length === 0;
  const sameAsReady =
    latest !== null &&
    (latest.status === "succeeded" || latest.status === "partial") &&
    latest.unit === unit &&
    same(latest.formats, asked) &&
    same(latest.layers ?? [SITE_BASE], [SITE_BASE, ...layers]);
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
          <label className={solidVoid ? "format wide on" : "format wide"}>
            <input
              type="checkbox"
              checked={solidVoid}
              onChange={(e) => setSolidVoid(e.target.checked)}
            />
            <strong>Solid–void diagram</strong>
            <span className="hint">Figure-ground sheet, printed to scale</span>
          </label>
        </div>
        {solidVoid && (
          <div className="segmented" role="group" aria-label="Sheet formats">
            {SHEET_FORMATS.map((f) => {
              const on = sheetFormats.includes(f);
              return (
                <button
                  key={f}
                  type="button"
                  aria-pressed={on}
                  className={on ? "on" : ""}
                  onClick={() =>
                    setSheetFormats(on ? sheetFormats.filter((x) => x !== f) : [...sheetFormats, f])
                  }
                >
                  {f.toUpperCase()}
                </button>
              );
            })}
          </div>
        )}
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
          disabled={busy || active || nothing || noSheet || outOfRuns}
          onClick={() =>
            start(`/projects/${project.id}/runs`, { layers, formats: asked, unit })
          }
        >
          {active ? "Working…" : busy ? "Starting…" : "Generate files"}
        </button>
        <p className="hint">
          {nothing
            ? "Pick at least one file."
            : noSheet
              ? "Pick PDF, SVG or PNG for the diagram."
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
                        key={fileKey(file)}
                        className="link"
                        href={`/api${file.url}`}
                        download={fileName(project, run, file)}
                      >
                        {fileLabel(file)}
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
        <Explainer
          unit={latest?.unit ?? unit}
          withLot={project.site !== null}
          withDiagram={solidVoid || (latest?.layers ?? []).includes("solid_void")}
        />
      </section>
    </>
  );
}
