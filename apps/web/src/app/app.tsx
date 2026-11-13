"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  api,
  type Coverage,
  type Lot,
  lotLabel,
  message,
  type Polygon,
  post,
  type Project,
  type Proposal,
  type Usage,
  type User,
  whenSignedOut,
} from "./api";
import Auth from "./auth";
import DrawPanel, { problems } from "./draw-panel";
import FindPanel from "./find-panel";
import { lotsTouch, type Point } from "./geo";
import SiteMap, { LOTS_MIN_ZOOM, type Mode, type View } from "./site-map";
import SitePanel from "./site-panel";

const DEFAULT_MAX_AREA_M2 = 1_000_000; // spec §16-5, until /usage answers
const FT = 0.3048;

function Welcome({ onStart }: { onStart: () => void }) {
  return (
    <section className="panel-section welcome">
      <h2>Start with your site</h2>
      <ol className="steps numbered">
        <li>
          <span className="step-dot" aria-hidden>
            1
          </span>
          <span>
            <strong>Find your site</strong>: type its address, or click your lot on the map.
          </span>
        </li>
        <li>
          <span className="step-dot" aria-hidden>
            2
          </span>
          <span>
            <strong>Pick your files</strong>: a 2D DXF drawing, a 3D Rhino model, or both.
          </span>
        </li>
        <li>
          <span className="step-dot" aria-hidden>
            3
          </span>
          <span>
            <strong>Download</strong> and open them in Rhino or AutoCAD, ready to draw on.
          </span>
        </li>
      </ol>
      <button className="button primary" onClick={onStart}>
        Find your site
      </button>
    </section>
  );
}

function Workspace({ user, onSignedOut }: { user: User; onSignedOut: () => void }) {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [loadError, setLoadError] = useState("");

  const [mode, setMode] = useState<Mode>("view");
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");

  // draw
  const [draft, setDraft] = useState<Point[]>([]);
  const [closed, setClosed] = useState(false);
  const [lotSite, setLotSite] = useState<Polygon | null>(null);

  // find
  const [picked, setPicked] = useState<Lot[]>([]);
  const [contextFt, setContextFt] = useState(500);
  // The API's answer for one set of picks and one size: shown only while it still matches.
  const [answer, setAnswer] = useState<{
    key: string;
    proposal: Proposal | null;
    problem: string;
  } | null>(null);
  const [lotsInView, setLotsInView] = useState<Lot[]>([]);
  const [zoomedIn, setZoomedIn] = useState(false);
  const [focus, setFocus] = useState<{ key: string; rings: number[][][] } | null>(null);
  const frameNextProposal = useRef(false);
  const lastView = useRef<View | null>(null);
  const viewRequest = useRef(0);

  const refreshUsage = useCallback(() => {
    api<Usage>("/usage")
      .then(setUsage)
      .catch(() => {});
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api<Project[]>("/projects"), api<Coverage>("/coverage")])
      .then(([found, area]) => {
        if (cancelled) return;
        setProjects(found);
        setSelectedId(found[0]?.id ?? null);
        setCoverage(area);
      })
      .catch((caught) => !cancelled && setLoadError(message(caught)));
    refreshUsage();
    return () => {
      cancelled = true;
    };
  }, [refreshUsage]);

  const selected = projects?.find((p) => p.id === selectedId) ?? null;
  const sites = useMemo(
    () => (projects ?? []).map((p) => ({ id: p.id, boundary: p.boundary, site: p.site })),
    [projects],
  );
  const maxAreaM2 = usage ? usage.max_area_km2 * 1e6 : DEFAULT_MAX_AREA_M2;
  const defaultName = `Site ${(projects?.length ?? 0) + 1}`;

  // --- modes ------------------------------------------------------------------------------

  const reset = useCallback(() => {
    setDraft([]);
    setClosed(false);
    setLotSite(null);
    setPicked([]);
    setAnswer(null);
    setSaveError("");
    setNameTouched(false);
  }, []);

  const startFinding = useCallback(() => {
    reset();
    setName(defaultName);
    setMode("find");
  }, [reset, defaultName]);

  const startDrawing = useCallback(() => {
    reset();
    setName(defaultName);
    setMode("draw");
  }, [reset, defaultName]);

  const stop = useCallback(() => {
    reset();
    setMode("view");
  }, [reset]);

  // Hand the proposal to the drawing tools: its corners can then be dragged.
  const adjust = (made: Proposal, keepName: string) => {
    setDraft(made.boundary.coordinates[0].slice(0, -1) as Point[]);
    setClosed(true);
    setLotSite(made.site);
    setName(keepName);
    setNameTouched(true);
    setSaveError("");
    setMode("draw");
  };

  // --- drawing ----------------------------------------------------------------------------

  const undo = useCallback(() => {
    setDraft((points) => points.slice(0, -1));
    setClosed(false);
  }, []);

  const finish = useCallback(() => {
    if (draft.length >= 3) setClosed(true);
  }, [draft.length]);

  // --- finding ----------------------------------------------------------------------------

  const fetchLots = useCallback((view: View) => {
    const request = ++viewRequest.current;
    if (view.zoom < LOTS_MIN_ZOOM) {
      setZoomedIn(false);
      return;
    }
    const bbox = view.bbox.map((v) => v.toFixed(6)).join(",");
    api<{ lots: Lot[]; truncated: boolean }>(`/lots?bbox=${bbox}`)
      .then(({ lots, truncated }) => {
        if (request !== viewRequest.current) return; // the map has moved on
        setZoomedIn(!truncated);
        if (!truncated) setLotsInView(lots);
      })
      .catch(() => {});
  }, []);

  const onView = useCallback(
    (view: View) => {
      lastView.current = view;
      if (mode === "find") fetchLots(view);
    },
    [mode, fetchLots],
  );

  useEffect(() => {
    if (mode === "find" && lastView.current) fetchLots(lastView.current);
  }, [mode, fetchLots]);

  const pickFromMap = useCallback(
    (id: string) => {
      const lot = lotsInView.find((l) => l.id === id);
      if (!lot) return;
      setPicked((current) => {
        if (current.some((l) => l.id === id)) return current.filter((l) => l.id !== id);
        // A lot next to the picked ones joins them; one elsewhere starts a new site.
        const next = current.some((l) =>
          lotsTouch(l.outline.coordinates[0], lot.outline.coordinates[0]),
        );
        return next ? [...current, lot] : [lot];
      });
    },
    [lotsInView],
  );

  const found = useCallback((lot: Lot) => {
    setPicked([lot]);
    frameNextProposal.current = true;
  }, []);

  // The site's name follows the first lot until the student types their own.
  const firstLot = picked[0];
  const shownName =
    mode === "find" && !nameTouched ? (firstLot ? lotLabel(firstLot) : defaultName) : name;

  // Ask for the site and area every time the picks or the size change.
  const pickedKey = picked.map((l) => l.id).join(",");
  const pickedIds = useMemo(() => (pickedKey ? pickedKey.split(",") : []), [pickedKey]);
  const requestKey = `${pickedKey}:${contextFt}`;
  const current = answer?.key === requestKey ? answer : null;
  const proposal = current?.proposal ?? null;
  const problem = current?.problem ?? "";
  const proposing = mode === "find" && pickedIds.length > 0 && current === null;
  useEffect(() => {
    if (mode !== "find" || pickedIds.length === 0) return;
    let cancelled = false;
    const key = `${pickedIds.join(",")}:${contextFt}`;
    post<Proposal>("/lots/outline", { lot_ids: pickedIds, context_m: contextFt * FT })
      .then((made) => {
        if (cancelled) return;
        setAnswer({ key, proposal: made, problem: "" });
        if (frameNextProposal.current) {
          frameNextProposal.current = false;
          setFocus({ key, rings: made.boundary.coordinates });
        }
      })
      .catch((caught) => {
        if (!cancelled) setAnswer({ key, proposal: null, problem: message(caught) });
      });
    return () => {
      cancelled = true;
    };
  }, [mode, pickedIds, contextFt]);

  // --- keyboard ---------------------------------------------------------------------------

  // Drawing: Backspace undoes, Enter finishes. Esc cancels drawing or finding. Typing in a
  // field is left alone, except Esc.
  useEffect(() => {
    if (mode === "view") return;
    const onKey = (event: KeyboardEvent) => {
      const typing = (event.target as HTMLElement | null)?.closest?.("input, textarea, select");
      if (event.key === "Escape") {
        stop();
      } else if (typing || mode !== "draw") {
        return;
      } else if (event.key === "Backspace" || event.key === "Delete") {
        event.preventDefault();
        undo();
      } else if (event.key === "Enter") {
        event.preventDefault();
        finish();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, stop, undo, finish]);

  // --- saving -----------------------------------------------------------------------------

  async function create(boundary: Polygon, site: Polygon | null) {
    setSaving(true);
    setSaveError("");
    try {
      const project = await post<Project>("/projects", {
        name: (mode === "find" ? shownName : name).trim(),
        boundary,
        ...(site ? { site } : {}),
      });
      setProjects((all) => [project, ...(all ?? [])]);
      setSelectedId(project.id);
      stop();
    } catch (caught) {
      setSaveError(message(caught));
    } finally {
      setSaving(false);
    }
  }

  function saveDrawing() {
    if (draft.length < 3 || problems(draft, coverage?.data_area ?? null, maxAreaM2).length) return;
    create({ type: "Polygon", coordinates: [[...draft, draft[0]]] }, lotSite);
  }

  function saveFound() {
    if (proposal) create(proposal.boundary, proposal.site);
  }

  async function remove(project: Project) {
    await api(`/projects/${project.id}`, { method: "DELETE" });
    const rest = (projects ?? []).filter((p) => p.id !== project.id);
    setProjects(rest);
    setSelectedId(rest[0]?.id ?? null);
    refreshUsage();
  }

  async function signOut() {
    await post("/auth/logout").catch(() => {});
    onSignedOut();
  }

  const renamed = (value: string) => {
    setName(value);
    setNameTouched(true);
  };

  return (
    <div className="workspace">
      <aside className="panel">
        <header className="panel-head">
          <strong className="wordmark">archiMap</strong>
          <span className="who">
            <span className="hint" title={user.email}>
              {user.email}
            </span>
            <button className="link" onClick={signOut}>
              Log out
            </button>
          </span>
        </header>

        {loadError && (
          <p className="banner error" role="alert">
            {loadError}
          </p>
        )}

        {mode === "find" ? (
          <FindPanel
            picked={picked}
            contextFt={contextFt}
            proposal={proposal}
            proposing={proposing}
            problem={problem}
            zoomedIn={zoomedIn}
            name={shownName}
            saving={saving}
            error={saveError}
            onFound={found}
            onRemove={(id) => setPicked((all) => all.filter((l) => l.id !== id))}
            onContext={setContextFt}
            onName={renamed}
            onSave={saveFound}
            onAdjust={() => proposal && adjust(proposal, shownName)}
            onDraw={startDrawing}
            onCancel={stop}
          />
        ) : mode === "draw" ? (
          <DrawPanel
            draft={draft}
            closed={closed}
            name={name}
            busy={saving}
            error={saveError}
            dataArea={coverage?.data_area ?? null}
            maxAreaM2={maxAreaM2}
            withLot={lotSite !== null}
            onName={renamed}
            onUndo={undo}
            onFinish={finish}
            onCancel={stop}
            onSave={saveDrawing}
          />
        ) : projects === null ? (
          !loadError && <p className="panel-section hint">Loading your sites…</p>
        ) : projects.length === 0 ? (
          <Welcome onStart={startFinding} />
        ) : (
          <>
            <section className="panel-section">
              <div className="row spread">
                <h3>Your sites</h3>
                <button className="button small" onClick={startFinding}>
                  + New site
                </button>
              </div>
              <ul className="projects">
                {projects.map((project) => (
                  <li key={project.id}>
                    <button
                      className={project.id === selectedId ? "project current" : "project"}
                      aria-current={project.id === selectedId}
                      onClick={() => setSelectedId(project.id)}
                    >
                      <span>{project.name}</span>
                      <span className="hint">
                        {(project.area_km2 * 247.105).toFixed(1)} acres
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
            {selected && (
              <SitePanel
                key={selected.id}
                project={selected}
                usage={usage}
                onUsageChanged={refreshUsage}
                onDelete={() => remove(selected)}
              />
            )}
          </>
        )}
      </aside>
      <SiteMap
        mode={mode}
        draft={draft}
        closed={closed}
        onDraftChange={setDraft}
        onClose={finish}
        lotSite={lotSite}
        sites={sites}
        selectedId={mode === "view" ? selectedId : null}
        onSelect={setSelectedId}
        lots={lotsInView}
        pickedIds={pickedIds}
        proposal={proposal}
        onPickLot={pickFromMap}
        onView={onView}
        focus={focus}
        dataArea={coverage?.data_area ?? null}
      />
    </div>
  );
}

export default function App() {
  // undefined: still asking the server who this is.
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    whenSignedOut(() => {
      setUser(null);
      setNotice("Your session ended. Log in again to pick up where you left off.");
    });
    api<User>("/auth/me")
      .then(setUser)
      .catch(() => setUser(null));
    return () => whenSignedOut(null);
  }, []);

  if (user === undefined) return <main className="center" aria-busy />;
  if (user === null) {
    return (
      <Auth
        notice={notice}
        onSignedIn={(signedIn) => {
          setNotice("");
          setUser(signedIn);
        }}
      />
    );
  }
  return <Workspace user={user} onSignedOut={() => setUser(null)} />;
}
