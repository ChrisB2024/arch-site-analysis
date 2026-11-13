"use client";

import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { api, type Lot, lotLabel, message, type Proposal } from "./api";
import { acres, extentM, sqft } from "./geo";

// How much to include around the lot (spec §16-36). White asks for three or four blocks
// of neighborhood context; Newark's blocks run 250 to 600 ft.
export const CONTEXT_FT = [250, 500, 1000];
const SEARCH_DELAY_MS = 200;
const FT = 0.3048;

/** Was the proposed area cut short at the edge of the data area? Compare it with the
 * rectangle it would be uncut: the lots' extent plus the chosen distance on every side. */
function cutShort(picked: Lot[], proposal: Proposal, feet: number) {
  const [w, h] = extentM(picked.map((lot) => lot.outline.coordinates[0]));
  const c = feet * FT;
  return proposal.boundary_area_m2 < 0.95 * (w + 2 * c) * (h + 2 * c);
}

function where(lot: Lot) {
  const parts = [];
  if (lot.also) parts.push(`on the map: ${lot.also}`);
  if (lot.place) parts.push(lot.place);
  if (lot.block && lot.lot) parts.push(`Block ${lot.block}, Lot ${lot.lot}`);
  return parts.join(" · ");
}

type Props = {
  picked: Lot[];
  contextFt: number;
  proposal: Proposal | null;
  proposing: boolean;
  problem: string;
  zoomedIn: boolean;
  name: string;
  saving: boolean;
  error: string;
  onFound: (lot: Lot) => void;
  onRemove: (id: string) => void;
  onContext: (feet: number) => void;
  onName: (name: string) => void;
  onSave: () => void;
  onAdjust: () => void;
  onDraw: () => void;
  onCancel: () => void;
};

export default function FindPanel(props: Props) {
  const { picked, contextFt, proposal, proposing, problem, zoomedIn, name, saving, error } = props;
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Lot[]>([]);
  const [searched, setSearched] = useState(""); // the query `results` answer
  const [searchError, setSearchError] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => input.current?.focus(), []);

  // Search as the student types, a moment after they pause. A slower, older answer never
  // replaces a newer one.
  useEffect(() => {
    const q = query.trim();
    if (!q) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      api<{ lots: Lot[] }>(`/lots/search?q=${encodeURIComponent(q)}`)
        .then(({ lots }) => {
          if (cancelled) return;
          setResults(lots);
          setSearched(q);
          setActive(0);
          setSearchError("");
        })
        .catch((caught) => !cancelled && setSearchError(message(caught)));
    }, SEARCH_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query]);

  const showing = query.trim() !== "" && searched === query.trim();

  function choose(lot: Lot) {
    props.onFound(lot);
    setQuery("");
    setResults([]);
    setSearched("");
  }

  function onKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && results.length) {
      event.preventDefault();
      setActive((i) => (i + 1) % results.length);
    } else if (event.key === "ArrowUp" && results.length) {
      event.preventDefault();
      setActive((i) => (i - 1 + results.length) % results.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (showing && results[active]) choose(results[active]);
    } else if (event.key === "Escape" && query) {
      event.stopPropagation(); // clear the box first; a second Esc cancels
      setQuery("");
      setResults([]);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (proposal && name.trim() && !saving) props.onSave();
  }

  return (
    <form className="panel-section find" onSubmit={submit}>
      <div className="row spread">
        <h2>Find your site</h2>
        <button type="button" className="link" onClick={props.onCancel}>
          Cancel
        </button>
      </div>

      <div className="search">
        <label htmlFor="lot-search">Type the address</label>
        <input
          id="lot-search"
          ref={input}
          type="search"
          autoComplete="off"
          spellCheck={false}
          placeholder="e.g. 132 Warren St"
          role="combobox"
          aria-expanded={showing && results.length > 0}
          aria-controls="lot-results"
          aria-activedescendant={showing && results[active] ? `lot-${results[active].id}` : undefined}
          value={query}
          maxLength={200}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onKey}
        />
        {showing && (
          <ul className="results" id="lot-results" role="listbox">
            {results.length === 0 ? (
              <li className="hint empty">
                No lot with that address in the dashed area. Try just the street name.
              </li>
            ) : (
              results.map((lot, i) => (
                <li
                  key={lot.id}
                  id={`lot-${lot.id}`}
                  role="option"
                  aria-selected={i === active}
                  className={i === active ? "active" : ""}
                  // Move, not enter: a list appearing under a still pointer must not
                  // change which result Enter picks.
                  onMouseMove={() => i !== active && setActive(i)}
                  onMouseDown={(e) => e.preventDefault()} // keep focus in the box
                  onClick={() => choose(lot)}
                >
                  <strong>{lotLabel(lot)}</strong>
                  <span className="hint">{where(lot)}</span>
                </li>
              ))
            )}
          </ul>
        )}
        {searchError && <p className="error">{searchError}</p>}
      </div>
      <p className="hint">
        Or click your lot on the map.{zoomedIn ? "" : " Zoom in to see the lots."}
      </p>

      {picked.length > 0 && (
        <>
          <div className="picked">
            <h3>{picked.length === 1 ? "Your lot" : `Your ${picked.length} lots`}</h3>
            <ul>
              {picked.map((lot) => (
                <li key={lot.id}>
                  <span>
                    <strong>{lotLabel(lot)}</strong>
                    <span className="hint"> {sqft(lot.area_m2)} sq ft</span>
                  </span>
                  <button
                    type="button"
                    className="link"
                    aria-label={`Remove ${lotLabel(lot)}`}
                    onClick={() => props.onRemove(lot.id)}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
            <p className="hint">Click a neighbouring lot to add it. Click elsewhere to start over.</p>
          </div>

          <div className="context">
            <h3>How much around it?</h3>
            <div className="segmented" role="radiogroup" aria-label="How much around the lot">
              {CONTEXT_FT.map((feet) => (
                <button
                  key={feet}
                  type="button"
                  role="radio"
                  aria-checked={contextFt === feet}
                  className={contextFt === feet ? "on" : ""}
                  onClick={() => props.onContext(feet)}
                >
                  {feet.toLocaleString("en-US")} ft
                </button>
              ))}
            </div>
            <p className="hint">The drawing and model cover your lot and this much on every side.</p>
          </div>

          {(proposal || proposing) && (
            <div className="readout" aria-live="polite">
              {proposal ? (
                <>
                  <strong>{acres(proposal.boundary_area_m2)} acres</strong>
                  <span className="hint">
                    in all, around {sqft(proposal.site_area_m2)} sq ft of lot
                  </span>
                </>
              ) : (
                <span className="hint">Working out the area…</span>
              )}
            </div>
          )}
          {proposal && cutShort(picked, proposal, contextFt) && (
            <p className="hint">
              Cut short where our data ends: the dashed area on the map.
            </p>
          )}
          {problem && (
            <p className="warn" role="status">
              {problem}
            </p>
          )}

          <label>
            Site name
            <input
              required
              maxLength={120}
              value={name}
              onChange={(e) => props.onName(e.target.value)}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="button primary" disabled={!proposal || !name.trim() || saving}>
            {saving ? "Saving…" : "Save site"}
          </button>
          {proposal && (
            <button type="button" className="link" onClick={props.onAdjust}>
              Adjust the outline by hand
            </button>
          )}
        </>
      )}

      <p className="hint switch">
        Not a single lot, or no address?{" "}
        <button type="button" className="link" onClick={props.onDraw}>
          Draw the outline yourself
        </button>
      </p>
    </form>
  );
}
