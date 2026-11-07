"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import { useEffect, useRef } from "react";

// OpenFreeMap basemap. Its attribution (OpenFreeMap, OpenMapTiles, OSM) comes from the
// style and must stay visible (spec P1).
const BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";
const NJIT: [number, number] = [-74.1786, 40.7425];

export default function SiteMap() {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let map: import("maplibre-gl").Map | undefined;
    let cancelled = false;

    // MapLibre touches `window` on import, so load it only in the browser.
    import("maplibre-gl").then(({ Map, NavigationControl, getVersion, setWorkerUrl }) => {
      if (cancelled || !container.current) return;
      // Copied into public/ by scripts/vendor-maplibre-worker.mjs; `v` busts stale caches.
      setWorkerUrl(`/vendor/maplibre-gl-worker.mjs?v=${getVersion()}`);
      map = new Map({
        container: container.current,
        style: BASEMAP_STYLE,
        center: NJIT,
        zoom: 15,
      });
      map.addControl(new NavigationControl(), "top-right");
      // Phase 2: terra-draw polygon tool, run panel, status, downloads (spec M12).
    });

    return () => {
      cancelled = true;
      map?.remove();
    };
  }, []);

  return <div ref={container} className="site-map" aria-label="Site map" />;
}
