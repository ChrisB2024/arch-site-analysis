"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { GeoJSONSource, Map as MapLibreMap } from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";

import type { Lot, MultiPolygon, Polygon, Proposal } from "./api";
import { bounds, outerRings, outside, type Point } from "./geo";

// OpenFreeMap basemap. Its attribution (OpenFreeMap, OpenMapTiles, OSM) comes from the
// style and must stay visible (spec P1).
const BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";
const NEWARK: Point = [-74.1716, 40.7445];
const INK = "#1f2937";
const ACCENT = "#c2410c";
const MUTED = "#8a8f98";
const LOT_LINE = "#a3a3a3";
// A second click this close to the last corner is a double-click, not a new corner.
const SAME_SPOT_PX = 6;
// Lots are drawn, and asked for, only this close in: further out they are a grey blur.
export const LOTS_MIN_ZOOM = 14.5;
const LOT_LAYERS = ["lots-fill", "lots-line", "lots-hover"];

export type Mode = "view" | "draw" | "find";
export type Site = { id: string; boundary: Polygon; site: Polygon | null };
export type View = { bbox: [number, number, number, number]; zoom: number };

type Props = {
  mode: Mode;
  // draw: the outline being drawn, and whether the first corner closed it
  draft: Point[];
  closed: boolean;
  onDraftChange: (points: Point[]) => void;
  onClose: () => void;
  lotSite: Polygon | null; // draw: the picked lot, while its outline is adjusted by hand
  // view: the student's saved sites
  sites: Site[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  // find: lots in view, the ones picked, and the area proposed around them
  lots: Lot[];
  pickedIds: string[];
  proposal: Proposal | null;
  onPickLot: (id: string) => void;
  onView: (view: View) => void;
  focus: { key: string; rings: number[][][] } | null; // frame this when the key changes
  dataArea: Polygon | MultiPolygon | null;
};

const EMPTY = { type: "FeatureCollection" as const, features: [] };

type Feature = {
  type: "Feature";
  properties: Record<string, string | number | boolean>;
  geometry:
    | { type: "Polygon"; coordinates: number[][][] }
    | { type: "LineString"; coordinates: number[][] }
    | { type: "MultiLineString"; coordinates: number[][][] }
    | { type: "Point"; coordinates: number[] };
};

const collection = (features: Feature[]) => ({ type: "FeatureCollection" as const, features });

function draftData(draft: Point[], closed: boolean) {
  const n = draft.length;
  const features: Feature[] = [];
  if (n >= 3) {
    features.push({
      type: "Feature",
      properties: { kind: "fill" },
      geometry: { type: "Polygon", coordinates: [[...draft, draft[0]]] },
    });
  }
  if (n >= 2) {
    features.push({
      type: "Feature",
      properties: { kind: "path" },
      geometry: { type: "LineString", coordinates: closed ? [...draft, draft[0]] : draft },
    });
  }
  if (n >= 3 && !closed) {
    features.push({
      type: "Feature",
      properties: { kind: "closing" },
      geometry: { type: "LineString", coordinates: [draft[n - 1], draft[0]] },
    });
  }
  draft.forEach((point, index) =>
    features.push({
      type: "Feature",
      properties: { index, closable: index === 0 && n >= 3 && !closed },
      geometry: { type: "Point", coordinates: point },
    }),
  );
  return collection(features);
}

function sitesData(sites: Site[], selectedId: string | null) {
  const features: Feature[] = [];
  for (const site of sites) {
    const selected = site.id === selectedId;
    features.push({
      type: "Feature",
      properties: { id: site.id, selected, kind: "area" },
      geometry: site.boundary,
    });
    if (site.site) {
      features.push({
        type: "Feature",
        properties: { id: site.id, selected, kind: "lot" },
        geometry: site.site,
      });
    }
  }
  return collection(features);
}

function lotsData(lots: Lot[], pickedIds: string[]) {
  const picked = new Set(pickedIds);
  return collection(
    lots.map((lot) => ({
      type: "Feature",
      properties: { id: lot.id, picked: picked.has(lot.id) },
      geometry: lot.outline,
    })),
  );
}

function proposalData(mode: Mode, proposal: Proposal | null, lotSite: Polygon | null) {
  const features: Feature[] = [];
  if (mode === "find" && proposal) {
    features.push({ type: "Feature", properties: { kind: "area" }, geometry: proposal.boundary });
  }
  if (mode === "draw" && lotSite) {
    features.push({ type: "Feature", properties: { kind: "lot" }, geometry: lotSite });
  }
  return collection(features);
}

export default function SiteMap(props: Props) {
  const { mode, draft, closed, sites, selectedId, dataArea, lots, pickedIds, proposal } = props;
  const { lotSite, focus } = props;
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  // Handlers are registered once, when the map loads; they read the latest props here.
  const latest = useRef(props);
  useEffect(() => {
    latest.current = props;
  });

  const source = (id: string) => mapRef.current?.getSource(id) as GeoJSONSource | undefined;

  const fit = useCallback((rings: number[][][], duration = 500) => {
    const map = mapRef.current;
    if (!map || rings.length === 0) return;
    map.fitBounds(bounds(rings), { padding: 60, maxZoom: 17.5, duration });
  }, []);

  useEffect(() => {
    let map: MapLibreMap | undefined;
    let cancelled = false;
    let drag: { index: number } | null = null;

    const clearRubber = () =>
      (map?.getSource("rubber") as GeoJSONSource | undefined)?.setData(EMPTY);
    const hoverLot = (id: string) =>
      map?.getLayer("lots-hover") && map.setFilter("lots-hover", ["==", ["get", "id"], id]);
    const endDrag = () => {
      if (!drag || !map) return;
      drag = null;
      map.getCanvas().style.cursor = "";
    };
    const reportView = () => {
      if (!map) return;
      const b = map.getBounds();
      latest.current.onView({
        bbox: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()],
        zoom: map.getZoom(),
      });
    };

    // MapLibre touches `window` on import, so load it only in the browser.
    import("maplibre-gl").then(({ Map, NavigationControl, getVersion, setWorkerUrl }) => {
      if (cancelled || !container.current) return;
      // Copied into public/ by scripts/vendor-maplibre-worker.mjs; `v` busts stale caches.
      setWorkerUrl(`/vendor/maplibre-gl-worker.mjs?v=${getVersion()}`);
      map = new Map({
        container: container.current,
        style: BASEMAP_STYLE,
        center: NEWARK,
        zoom: 15.5,
      });
      map.addControl(new NavigationControl({ showCompass: false }), "top-right");
      map.doubleClickZoom.disable(); // too easy to hit while placing corners

      map.on("load", () => {
        if (!map) return;
        for (const id of ["outside", "data-area", "sites", "lots", "proposal", "draft", "rubber"]) {
          map.addSource(id, { type: "geojson", data: EMPTY });
        }
        map.addLayer({
          id: "outside-fill",
          type: "fill",
          source: "outside",
          paint: { "fill-color": INK, "fill-opacity": 0.1 },
        });
        map.addLayer({
          id: "data-area-line",
          type: "line",
          source: "data-area",
          paint: {
            "line-color": INK,
            "line-opacity": 0.6,
            "line-width": 1.5,
            "line-dasharray": [3, 2],
          },
        });
        // Lots, under everything the student made. Nearly invisible fill: it is what a click
        // lands on.
        map.addLayer({
          id: "lots-fill",
          type: "fill",
          source: "lots",
          minzoom: LOTS_MIN_ZOOM,
          layout: { visibility: "none" },
          paint: {
            "fill-color": ACCENT,
            "fill-opacity": ["case", ["get", "picked"], 0.4, 0.01],
          },
        });
        map.addLayer({
          id: "lots-line",
          type: "line",
          source: "lots",
          minzoom: LOTS_MIN_ZOOM,
          layout: { visibility: "none" },
          paint: {
            "line-color": ["case", ["get", "picked"], ACCENT, LOT_LINE],
            "line-width": ["case", ["get", "picked"], 2, 0.7],
          },
        });
        map.addLayer({
          id: "lots-hover",
          type: "line",
          source: "lots",
          minzoom: LOTS_MIN_ZOOM,
          layout: { visibility: "none" },
          filter: ["==", ["get", "id"], ""],
          paint: { "line-color": INK, "line-width": 2 },
        });
        map.addLayer({
          id: "sites-fill",
          type: "fill",
          source: "sites",
          filter: ["==", ["get", "kind"], "area"],
          paint: {
            "fill-color": INK,
            "fill-opacity": ["case", ["get", "selected"], 0.1, 0.04],
          },
        });
        map.addLayer({
          id: "sites-line",
          type: "line",
          source: "sites",
          filter: ["==", ["get", "kind"], "area"],
          paint: {
            "line-color": ["case", ["get", "selected"], INK, MUTED],
            "line-width": ["case", ["get", "selected"], 2.5, 1.2],
          },
        });
        map.addLayer({
          id: "sites-lot",
          type: "fill",
          source: "sites",
          filter: ["==", ["get", "kind"], "lot"],
          paint: {
            "fill-color": ACCENT,
            "fill-opacity": ["case", ["get", "selected"], 0.55, 0.2],
          },
        });
        map.addLayer({
          id: "proposal-fill",
          type: "fill",
          source: "proposal",
          filter: ["==", ["get", "kind"], "area"],
          paint: { "fill-color": ACCENT, "fill-opacity": 0.06 },
        });
        map.addLayer({
          id: "proposal-line",
          type: "line",
          source: "proposal",
          filter: ["==", ["get", "kind"], "area"],
          paint: { "line-color": ACCENT, "line-width": 2, "line-dasharray": [2, 1.5] },
        });
        map.addLayer({
          id: "proposal-lot",
          type: "fill",
          source: "proposal",
          filter: ["==", ["get", "kind"], "lot"],
          paint: { "fill-color": ACCENT, "fill-opacity": 0.45 },
        });
        map.addLayer({
          id: "draft-fill",
          type: "fill",
          source: "draft",
          filter: ["==", ["geometry-type"], "Polygon"],
          paint: { "fill-color": ACCENT, "fill-opacity": 0.12 },
        });
        map.addLayer({
          id: "draft-line",
          type: "line",
          source: "draft",
          filter: ["==", ["get", "kind"], "path"],
          paint: { "line-color": ACCENT, "line-width": 2.5 },
        });
        map.addLayer({
          id: "draft-closing",
          type: "line",
          source: "draft",
          filter: ["==", ["get", "kind"], "closing"],
          paint: {
            "line-color": ACCENT,
            "line-width": 1.5,
            "line-opacity": 0.6,
            "line-dasharray": [2, 2],
          },
        });
        map.addLayer({
          id: "rubber",
          type: "line",
          source: "rubber",
          paint: {
            "line-color": ACCENT,
            "line-width": 1.5,
            "line-opacity": 0.7,
            "line-dasharray": [1, 1.5],
          },
        });
        map.addLayer({
          id: "draft-points",
          type: "circle",
          source: "draft",
          filter: ["==", ["geometry-type"], "Point"],
          paint: {
            "circle-radius": ["case", ["get", "closable"], 8, 5.5],
            "circle-color": ["case", ["get", "closable"], ACCENT, "#ffffff"],
            "circle-stroke-color": ACCENT,
            "circle-stroke-width": 2,
          },
        });

        map.on("click", (event) => {
          if (!map) return;
          const now = latest.current;
          if (now.mode === "find") {
            const lot = map.queryRenderedFeatures(event.point, { layers: ["lots-fill"] })[0];
            if (lot?.properties?.id) now.onPickLot(String(lot.properties.id));
            return;
          }
          if (now.mode === "draw") {
            const corner = map.queryRenderedFeatures(event.point, { layers: ["draft-points"] })[0];
            if (corner) {
              // Clicking the first corner closes the outline; other corners are for dragging.
              if (corner.properties?.closable) now.onClose();
              return;
            }
            if (now.closed) return;
            const last = now.draft[now.draft.length - 1];
            if (last) {
              const p = map.project(last);
              if (Math.hypot(p.x - event.point.x, p.y - event.point.y) < SAME_SPOT_PX) return;
            }
            clearRubber();
            now.onDraftChange([...now.draft, [event.lngLat.lng, event.lngLat.lat]]);
            return;
          }
          const site = map.queryRenderedFeatures(event.point, { layers: ["sites-fill"] })[0];
          if (site?.properties?.id) now.onSelect(String(site.properties.id));
        });

        // Drag a corner: mouse or one finger. preventDefault stops the map from panning.
        map.on("mousedown", "draft-points", (event) => {
          if (latest.current.mode !== "draw" || !map) return;
          event.preventDefault();
          drag = { index: Number(event.features?.[0]?.properties?.index) };
          clearRubber(); // it points at where the pointer was, not where the corner goes
          map.getCanvas().style.cursor = "grabbing";
        });
        map.on("touchstart", "draft-points", (event) => {
          if (latest.current.mode !== "draw" || event.points.length !== 1) return;
          event.preventDefault();
          drag = { index: Number(event.features?.[0]?.properties?.index) };
          clearRubber();
        });
        const moveCorner = (lngLat: { lng: number; lat: number }) => {
          if (!drag) return false;
          const now = latest.current;
          const index = drag.index;
          now.onDraftChange(
            now.draft.map((p, i) => (i === index ? ([lngLat.lng, lngLat.lat] as Point) : p)),
          );
          return true;
        };
        map.on("touchmove", (event) => {
          if (moveCorner(event.lngLat)) event.preventDefault();
        });
        map.on("touchend", endDrag);
        map.on("mouseup", endDrag);

        map.on("mousemove", (event) => {
          if (!map || moveCorner(event.lngLat)) return;
          const now = latest.current;
          if (now.mode === "find") {
            const lot = map.queryRenderedFeatures(event.point, { layers: ["lots-fill"] })[0];
            hoverLot(lot?.properties?.id ? String(lot.properties.id) : "");
            map.getCanvas().style.cursor = lot ? "pointer" : "";
            return;
          }
          if (now.mode !== "draw" || now.closed || now.draft.length === 0) return;
          // The next edge follows the pointer, and so does the edge back to the start.
          const cursor: Point = [event.lngLat.lng, event.lngLat.lat];
          const lines = [[now.draft[now.draft.length - 1], cursor]];
          if (now.draft.length >= 2) lines.push([cursor, now.draft[0]]);
          (map.getSource("rubber") as GeoJSONSource | undefined)?.setData({
            type: "Feature",
            properties: {},
            geometry: { type: "MultiLineString", coordinates: lines },
          });
        });
        map.on("mouseout", () => {
          clearRubber();
          hoverLot("");
        });

        map.on("mouseenter", "draft-points", (event) => {
          if (!map || latest.current.mode !== "draw" || drag) return;
          map.getCanvas().style.cursor = event.features?.[0]?.properties?.closable
            ? "pointer"
            : "grab";
        });
        map.on("mouseleave", "draft-points", () => {
          if (map && !drag) map.getCanvas().style.cursor = "";
        });
        map.on("mouseenter", "sites-fill", () => {
          if (map && latest.current.mode === "view") map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", "sites-fill", () => {
          if (map && latest.current.mode === "view") map.getCanvas().style.cursor = "";
        });
        map.on("moveend", reportView);

        mapRef.current = map;
        setReady(true);
        reportView();
      });
    });

    // A drag released outside the map still ends.
    window.addEventListener("mouseup", endDrag);
    return () => {
      cancelled = true;
      window.removeEventListener("mouseup", endDrag);
      mapRef.current = null;
      map?.remove();
    };
  }, []);

  // The data area: dashed outline, everything else shaded. First view frames it, unless a
  // site is already selected (that view wins below).
  const framedArea = useRef(false);
  useEffect(() => {
    if (!ready || !dataArea) return;
    source("data-area")?.setData({ type: "Feature", properties: {}, geometry: dataArea });
    source("outside")?.setData({ type: "Feature", properties: {}, geometry: outside(dataArea) });
    if (!framedArea.current && !latest.current.selectedId) fit(outerRings(dataArea), 0);
    framedArea.current = true;
  }, [ready, dataArea, fit]);

  useEffect(() => {
    if (ready) source("sites")?.setData(sitesData(sites, selectedId));
  }, [ready, sites, selectedId]);

  // Frame a site when it becomes the selected one.
  const framedSite = useRef<string | null>(null);
  useEffect(() => {
    if (!ready || mode !== "view" || !selectedId || framedSite.current === selectedId) return;
    const site = sites.find((s) => s.id === selectedId);
    if (!site) return;
    framedSite.current = selectedId;
    fit(site.boundary.coordinates);
  }, [ready, mode, selectedId, sites, fit]);

  useEffect(() => {
    if (!ready) return;
    source("draft")?.setData(draftData(draft, closed));
    if (mode !== "draw" || closed) source("rubber")?.setData(EMPTY);
  }, [ready, draft, closed, mode]);

  useEffect(() => {
    if (ready) source("lots")?.setData(lotsData(lots, pickedIds));
  }, [ready, lots, pickedIds]);

  useEffect(() => {
    if (ready) source("proposal")?.setData(proposalData(mode, proposal, lotSite));
  }, [ready, mode, proposal, lotSite]);

  // Lots show only while finding a site.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const id of LOT_LAYERS) {
      map.setLayoutProperty(id, "visibility", mode === "find" ? "visible" : "none");
    }
    if (mode !== "find") {
      map.setFilter("lots-hover", ["==", ["get", "id"], ""]);
      map.getCanvas().style.cursor = "";
    }
  }, [ready, mode]);

  const focusKey = focus?.key;
  useEffect(() => {
    if (ready && focus) fit(focus.rings);
    // Only a new key moves the map: the same focus re-rendered must not undo a pan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, focusKey, fit]);

  // Starting to draw or find: make sure the data area is on screen.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || mode === "view" || !dataArea) return;
    const [[x0, y0], [x1, y1]] = bounds(outerRings(dataArea));
    const view = map.getBounds();
    const visible =
      x0 < view.getEast() && x1 > view.getWest() && y0 < view.getNorth() && y1 > view.getSouth();
    if (!visible) fit(outerRings(dataArea));
  }, [ready, mode, dataArea, fit]);

  return (
    <div className={mode === "draw" ? "site-map drawing" : "site-map"}>
      {/* MapLibre adds its own classes to this element: React must never rewrite them. */}
      <div ref={container} className="site-map-canvas" aria-label="Site map" />
      {dataArea && (
        <div className="map-legend">
          <span className="legend-swatch" aria-hidden />
          <span>Data is available inside the dashed area.</span>
          <button className="link" onClick={() => fit(outerRings(dataArea))}>
            Show it
          </button>
        </div>
      )}
    </div>
  );
}
