import type { NextConfig } from "next";

// The browser only ever talks to this origin. /api/* and /health/* are proxied to FastAPI, so the
// refresh-token cookie stays first-party (httpOnly, SameSite=Strict) and the browser needs no CORS.
const API_ORIGIN = process.env.JARVIS_API_ORIGIN ?? "http://127.0.0.1:8040";
const isProd = process.env.NODE_ENV === "production";

const csp = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  // Spoken replies play from in-memory blob: URLs.
  "media-src 'self' blob:",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "no-referrer" },
  // Microphone is enabled for this origin only (voice input, Phase 4).
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self)" },
  ...(isProd ? [{ key: "Content-Security-Policy", value: csp }] : []),
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` },
      { source: "/health/:path*", destination: `${API_ORIGIN}/health/:path*` },
    ];
  },
  async headers() {
    return [
      // Everything except the workspace preview, which FastAPI serves with its own sandbox CSP
      // (frame-ancestors 'self') so the workspace page can show it in an iframe.
      { source: "/((?!api/v1/workspace/preview/).*)", headers: securityHeaders },
      {
        source: "/api/v1/workspace/preview/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "SAMEORIGIN" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
};

export default nextConfig;
