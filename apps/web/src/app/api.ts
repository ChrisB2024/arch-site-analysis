// The one way the app talks to the API. Every error becomes an ApiError carrying the
// API's `{code, message}` (spec §5.3), so screens can show the message as it is.

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

// Called when the session ends mid-use (a 401 on anything but the auth routes), so the
// app can go back to the log-in screen instead of failing request by request.
let onSignedOut: (() => void) | null = null;
export function whenSignedOut(handler: (() => void) | null) {
  onSignedOut = handler;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(0, "offline", "Can't reach the server. Check your connection.");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) onSignedOut?.();
    throw new ApiError(
      response.status,
      body?.code ?? "error",
      body?.message ?? "Something went wrong.",
    );
  }
  return body as T;
}

export const post = <T,>(path: string, body?: unknown, headers: Record<string, string> = {}) =>
  api<T>(path, {
    method: "POST",
    headers: { ...(body === undefined ? {} : { "content-type": "application/json" }), ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const message = (error: unknown) =>
  error instanceof ApiError ? error.message : "Something went wrong. Try again.";

export type Polygon = { type: "Polygon"; coordinates: number[][][] };
export type MultiPolygon = { type: "MultiPolygon"; coordinates: number[][][][] };

export type Project = {
  id: string;
  name: string;
  area_km2: number;
  boundary: Polygon;
  site: Polygon | null; // the student's own lot, when they picked one (spec §5.6)
  created_at: string;
};

// A tax lot, as much of it as a student may see (spec §5.6, S10).
export type Lot = {
  id: string;
  address: string | null;
  also: string | null; // the street's name on the map, when the tax record differs
  place: string | null;
  block: string | null;
  lot: string | null;
  area_m2: number;
  outline: Polygon;
};

export const lotLabel = (lot: Lot) =>
  lot.address ?? `Block ${lot.block ?? "?"}, Lot ${lot.lot ?? "?"}`;

// The site and analysis area the API proposes for picked lots.
export type Proposal = {
  site: Polygon;
  boundary: Polygon;
  site_area_m2: number;
  boundary_area_m2: number;
};

export type RunStatus = "queued" | "running" | "succeeded" | "partial" | "failed" | "expired";

export type Run = {
  id: string;
  status: RunStatus;
  progress: number;
  created_at: string;
  layers: string[]; // "site_base", plus the diagrams asked for
  formats: string[];
  unit: "ft" | "m";
  style: string | null; // the sheets' preset; null without a diagram
  missing: { layer: string; reason: string }[];
  error_code: string | null;
  // `layer` is "site_base" for the CAD files, or the diagram a sheet shows (spec §5.3)
  artifacts: { layer: string; kind: string; url: string; bytes: number }[];
  sources: { id: string; version: string; license: string; attribution: string }[];
};

export const FINAL: RunStatus[] = ["succeeded", "partial", "failed", "expired"];

export type Usage = {
  runs_left: number;
  runs_limit: number;
  period_end: string;
  max_area_km2: number;
};

export type Coverage = { data_area: Polygon | MultiPolygon; snapshot: string };

export type User = { id: string; email: string };
