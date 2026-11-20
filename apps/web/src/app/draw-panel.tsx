"use client";

import { type FormEvent, useEffect, useRef } from "react";

import type { MultiPolygon, Polygon } from "./api";
import { acres, areaM2, crossesItself, insideArea, MIN_AREA_M2, type Point, sqft } from "./geo";

/** What stops this outline from being saved, in the order a student should fix it. */
export function problems(
  draft: Point[],
  dataArea: Polygon | MultiPolygon | null,
  maxAreaM2: number,
): string[] {
  const found: string[] = [];
  if (dataArea && draft.length > 0 && !insideArea(draft, dataArea)) {
    found.push("Part of the outline is outside the dashed area, where we have no data.");
  }
  if (draft.length < 3) return found;
  if (crossesItself(draft)) {
    found.push("The outline crosses itself. Drag a corner to untangle it, or undo.");
  }
  const area = areaM2(draft);
  if (area < MIN_AREA_M2) {
    found.push(`Too small: a site needs at least ${sqft(MIN_AREA_M2)} sq ft.`);
  } else if (area > maxAreaM2) {
    found.push(`Too large: your plan allows up to ${acres(maxAreaM2)} acres.`);
  }
  return found;
}

type Props = {
  draft: Point[];
  closed: boolean;
  name: string;
  busy: boolean;
  error: string;
  dataArea: Polygon | MultiPolygon | null;
  maxAreaM2: number;
  withLot: boolean; // adjusting the outline proposed around a picked lot
  onName: (name: string) => void;
  onUndo: () => void;
  onFinish: () => void;
  onCancel: () => void;
  onSave: () => void;
};

export default function DrawPanel(props: Props) {
  const { draft, closed, name, busy, error, dataArea, maxAreaM2, withLot } = props;
  const nameInput = useRef<HTMLInputElement>(null);
  const n = draft.length;
  const area = areaM2(draft);
  const issues = problems(draft, dataArea, maxAreaM2);
  const step = closed ? 3 : n >= 3 ? 2 : 1;
  const canSave = n >= 3 && issues.length === 0 && name.trim().length > 0 && !busy;

  // Once the outline is finished, the next thing to do is name it.
  useEffect(() => {
    if (closed) nameInput.current?.focus();
  }, [closed]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSave) props.onSave();
  }

  const steps = withLot
    ? ["Drag the corners to change the area around your lot.", "Keep your lot inside it.", "Save it."]
    : [
        "Click the map at each corner of your site.",
        "Click the first corner again to finish.",
        "Name your site and save it.",
      ];

  return (
    <form className="panel-section draw" onSubmit={submit}>
      <div className="row spread">
        <h2>{withLot ? "Adjust the outline" : "Outline your site"}</h2>
        <button type="button" className="link" onClick={props.onCancel}>
          Cancel
        </button>
      </div>
      <ol className="steps">
        {steps.map((text, i) => (
          <li
            key={text}
            className={withLot ? "" : i + 1 < step ? "done" : i + 1 === step ? "current" : ""}
          >
            <span className="step-dot" aria-hidden>
              {!withLot && i + 1 < step ? "✓" : i + 1}
            </span>
            <span>{text}</span>
          </li>
        ))}
      </ol>

      <div className="readout" aria-live="polite">
        {n >= 3 ? (
          <>
            <strong>{acres(area)} acres</strong>
            <span className="hint">
              {sqft(area)} sq ft · {n} corners
            </span>
          </>
        ) : (
          <span className="hint">
            {n === 0 ? "No corners yet." : `${n} corner${n === 1 ? "" : "s"}: add ${3 - n} more.`}
          </span>
        )}
      </div>

      {issues.map((issue) => (
        <p key={issue} className="warn" role="status">
          {issue}
        </p>
      ))}

      <div className="row">
        <button type="button" className="button" disabled={n === 0} onClick={props.onUndo}>
          Undo corner
        </button>
        {n >= 3 && !closed && (
          <button type="button" className="button" onClick={props.onFinish}>
            Finish outline
          </button>
        )}
      </div>
      <p className="hint">Drag a corner to move it. Backspace undoes, Esc cancels.</p>

      <label>
        Site name
        <input
          ref={nameInput}
          required
          maxLength={120}
          placeholder="Studio 5 – James St"
          value={name}
          onChange={(e) => props.onName(e.target.value)}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button className="button primary" disabled={!canSave}>
        {busy ? "Saving…" : "Save site"}
      </button>
    </form>
  );
}
