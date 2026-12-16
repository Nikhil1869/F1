/**
 * The browser only ever talks to this Next.js origin. Requests to /api/* are
 * proxied server-side to the Flask API at BACKEND_URL, so:
 *   - no CORS configuration is needed on the API,
 *   - the session cookie stays first-party,
 *   - no backend URL or secret is shipped in client JavaScript.
 *
 * BACKEND_URL is read at build time. Set it in Vercel's project settings
 * (e.g. https://f1-data-lab-api.onrender.com). It defaults to the local
 * Flask dev server. It must NOT be a NEXT_PUBLIC_* variable.
 */
const BACKEND_URL = (process.env.BACKEND_URL || 'http://127.0.0.1:5000').replace(/\/+$/, '');

if (process.env.VERCEL && (!process.env.ORIGIN_SECRET || !/^https:\/\/[a-z0-9.-]+$/i.test(BACKEND_URL))) {
  throw new Error('Set ORIGIN_SECRET and a valid HTTPS API origin on Vercel.');
}

const isDev = process.env.NODE_ENV !== 'production';
const isHosted = Boolean(process.env.VERCEL);

// Everything is first-party: the API is proxied under /api and fonts are
// self-hosted by next/font. 'unsafe-inline' scripts are needed because Next.js
// inlines its bootstrap scripts without a nonce (see docs/SECURITY_AUDIT.md);
// 'unsafe-eval' only in development for React Refresh.
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "media-src 'self' blob:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(isHosted ? ['upgrade-insecure-requests'] : []),
].join('; ');

const securityHeaders = [
  ...(/^[a-f0-9]{40}$/.test(process.env.VERCEL_GIT_COMMIT_SHA || '')
    ? [{ key: 'X-Frontend-Commit', value: process.env.VERCEL_GIT_COMMIT_SHA }]
    : []),
  { key: 'Content-Security-Policy', value: contentSecurityPolicy },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'Permissions-Policy', value: 'camera=(), geolocation=(), microphone=(self)' },
  ...(isHosted ? [{ key: 'Strict-Transport-Security', value: 'max-age=31536000' }] : []),
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Browser tests build into their own directory (see playwright.config.mjs)
  // so a fixture-backed build never overwrites or reuses the normal one.
  distDir: process.env.NEXT_DIST_DIR || '.next',
  // Season comparisons and calendar podiums can take longer on a cold cache.
  experimental: { proxyTimeout: 180_000 },
  poweredByHeader: false,
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${BACKEND_URL}/api/:path*`,
      },
    ];
  },
  async headers() {
    return [{ source: '/:path*', headers: securityHeaders }];
  },
};

export default nextConfig;
