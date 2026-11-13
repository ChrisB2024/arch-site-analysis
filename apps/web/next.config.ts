import type { NextConfig } from "next";

// The browser only ever talks to this origin. `/api/*` is passed on to the API, so the
// session cookie is same-origin and the API's Origin check (spec §10.1) sees this app.
const API_URL = process.env.API_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/:path*` }];
  },
};

export default nextConfig;
