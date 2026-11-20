// Geometry for live feedback while a student draws. Display only: the API measures and
// validates every outline itself (spec T7, §5.2), and its answer is the one that counts.

import type { MultiPolygon, Polygon } from "./api";

export type Point = [number, number]; // lon, lat

// Radius of curvature at Newark's latitude (~40.7°): keeps the spherical area within
// about 0.1% of the API's ellipsoidal one there.
const R = 6_375_000;
const RAD = Math.PI / 180;

export const MIN_AREA_M2 = 500; // spec §5.2
const M2_PER_ACRE = 4046.8564224;
const SQFT_PER_M2 = 10.7639104;

/** Area of the polygon the points outline (closing edge implied), in m². */
export function areaM2(points: Point[]): number {
  const n = points.length;
  if (n < 3) return 0;
  let sum = 0;
  for (let i = 0; i < n; i++) {
    const prev = points[(i - 1 + n) % n];
    const next = points[(i + 1) % n];
    sum += (next[0] - prev[0]) * RAD * Math.sin(points[i][1] * RAD);
  }
  return Math.abs((sum * R * R) / 2);
}

export function acres(m2: number): string {
  const a = m2 / M2_PER_ACRE;
  return a < 10 ? a.toFixed(2) : a.toFixed(1);
}

export function sqft(m2: number): string {
  return Math.round(m2 * SQFT_PER_M2).toLocaleString("en-US");
}

function orient(a: Point, b: Point, c: Point): number {
  return Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
}

function within(a: Point, b: Point, c: Point): boolean {
  return (
    Math.min(a[0], b[0]) <= c[0] &&
    c[0] <= Math.max(a[0], b[0]) &&
    Math.min(a[1], b[1]) <= c[1] &&
    c[1] <= Math.max(a[1], b[1])
  );
}

function segmentsMeet(p1: Point, p2: Point, p3: Point, p4: Point): boolean {
  const d1 = orient(p3, p4, p1);
  const d2 = orient(p3, p4, p2);
  const d3 = orient(p1, p2, p3);
  const d4 = orient(p1, p2, p4);
  if (d1 * d2 < 0 && d3 * d4 < 0) return true;
  return (
    (d1 === 0 && within(p3, p4, p1)) ||
    (d2 === 0 && within(p3, p4, p2)) ||
    (d3 === 0 && within(p1, p2, p3)) ||
    (d4 === 0 && within(p1, p2, p4))
  );
}

/** Whether the closed outline crosses or touches itself. */
export function crossesItself(points: Point[]): boolean {
  const n = points.length;
  if (n < 4) return false;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const adjacent = j === i + 1 || (i === 0 && j === n - 1);
      if (adjacent) continue;
      if (segmentsMeet(points[i], points[(i + 1) % n], points[j], points[(j + 1) % n])) {
        return true;
      }
    }
  }
  return false;
}

function inRing(point: Point, ring: number[][]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > point[1] !== yj > point[1] && point[0] < ((xj - xi) * (point[1] - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

function polygons(area: Polygon | MultiPolygon): number[][][][] {
  return area.type === "Polygon" ? [area.coordinates] : area.coordinates;
}

/** Whether every corner lies inside the area. (The API also checks the edges.) */
export function insideArea(points: Point[], area: Polygon | MultiPolygon): boolean {
  return points.every((point) =>
    polygons(area).some(
      ([outer, ...holes]) => inRing(point, outer) && !holes.some((hole) => inRing(point, hole)),
    ),
  );
}

export function bounds(rings: number[][][]): [Point, Point] {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const ring of rings) {
    for (const [x, y] of ring) {
      x0 = Math.min(x0, x);
      y0 = Math.min(y0, y);
      x1 = Math.max(x1, x);
      y1 = Math.max(y1, y);
    }
  }
  return [
    [x0, y0],
    [x1, y1],
  ];
}

export function outerRings(area: Polygon | MultiPolygon): number[][][] {
  return polygons(area).map(([outer]) => outer);
}

function signedArea(ring: number[][]): number {
  let sum = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    sum += (ring[j][0] - ring[i][0]) * (ring[j][1] + ring[i][1]);
  }
  return sum;
}

/** The whole world with the area cut out: shading for "no data here". Holes must wind
 * the other way from the outer ring, or the map draws them filled. */
export function outside(area: Polygon | MultiPolygon): Polygon {
  const world = [
    [-179, -85],
    [179, -85],
    [179, 85],
    [-179, 85],
    [-179, -85],
  ];
  const sign = Math.sign(signedArea(world));
  const holes = outerRings(area).map((ring) =>
    Math.sign(signedArea(ring)) === sign ? [...ring].reverse() : ring,
  );
  return { type: "Polygon", coordinates: [world, ...holes] };
}

const M_PER_DEG_LAT = 110_950; // near 40.7° N

/** Metres per degree of longitude and latitude at this latitude. */
function scale(lat: number): [number, number] {
  return [M_PER_DEG_LAT * Math.cos(lat * RAD), M_PER_DEG_LAT];
}

function nearSegment(p: number[], a: number[], b: number[], kx: number, ky: number): number {
  const [px, py] = [(p[0] - a[0]) * kx, (p[1] - a[1]) * ky];
  const [dx, dy] = [(b[0] - a[0]) * kx, (b[1] - a[1]) * ky];
  const length2 = dx * dx + dy * dy;
  const t = length2 === 0 ? 0 : Math.max(0, Math.min(1, (px * dx + py * dy) / length2));
  return Math.hypot(px - t * dx, py - t * dy);
}

/** Do two lots share an edge? True when a corner of either lies on the other's outline,
 * within `toleranceM`: neighbours always have one, since one edge ends along the other. */
export function lotsTouch(a: number[][], b: number[][], toleranceM = 1): boolean {
  const [kx, ky] = scale(a[0][1]);
  const onOutline = (corners: number[][], ring: number[][]) =>
    corners.some((p) =>
      ring.some((start, i) => i > 0 && nearSegment(p, ring[i - 1], start, kx, ky) <= toleranceM),
    );
  return onOutline(a, b) || onOutline(b, a);
}

/** Width and height of the rings' extent, in metres. */
export function extentM(rings: number[][][]): [number, number] {
  const [[x0, y0], [x1, y1]] = bounds(rings);
  const [kx, ky] = scale((y0 + y1) / 2);
  return [(x1 - x0) * kx, (y1 - y0) * ky];
}

/** A safe file name from a project name: "Studio 5 – James St" → "Studio-5-James-St". */
export function fileStem(name: string): string {
  const stem = name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^A-Za-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
  return stem || "site";
}
