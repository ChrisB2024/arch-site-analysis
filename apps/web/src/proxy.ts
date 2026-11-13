import { type NextRequest, NextResponse } from "next/server";

// Every /api/* request is passed to the API by the rewrite in next.config.ts. On its way it
// gets the shared secret only this server knows (spec S12), so the hosted API can refuse
// anything that didn't come through the web app. A browser's own attempt at the header is
// dropped. Locally there is no secret, and the local API asks for none.
const HEADER = "x-archimap-proxy";

export function proxy(request: NextRequest) {
  const headers = new Headers(request.headers);
  headers.delete(HEADER);
  const secret = process.env.PROXY_SECRET;
  if (secret) headers.set(HEADER, secret);
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: "/api/:path*" };
