import { NextResponse } from 'next/server';

/**
 * Runs on the Next.js server for /api/* before the rewrite to the Flask API
 * (next.config.mjs). It adds the shared ORIGIN_SECRET so the API knows the
 * request really came through this website and can trust the visitor IP
 * that Vercel forwards (see services/client_ip.py). The secret is a
 * server-only environment variable: it never reaches the browser, and any
 * value a visitor sends in the same header is overwritten.
 */
export function proxy(request) {
  const secret = process.env.ORIGIN_SECRET;
  if (!secret) return NextResponse.next();
  const headers = new Headers(request.headers);
  headers.set('x-origin-secret', secret);
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: '/api/:path*' };
