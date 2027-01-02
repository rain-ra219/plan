import { readFileSync } from "node:fs";

// Inline the existing login styles at build time. The first visit needs no asset fetch.
const read = path => readFileSync(new URL(path, import.meta.url), "utf8");
const guestPage = read("./guest-login.html").replace("/* login.css */", read("./app/login/login.css"));

/** @type {import('next').NextConfig} */
const nextConfig = {
  env: { PLAN_GUEST_PAGE: guestPage },
  reactStrictMode: true,
  devIndicators: false,
  poweredByHeader: false,
  output: "standalone",
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // Retrieval, tool routing and answer generation share one HTTP request.
  // Next's 30s rewrite timeout can discard a successful slower answer.
  experimental: { proxyTimeout: 180_000 },
  async rewrites() {
    const backend = process.env.BACKEND_INTERNAL_URL
      || (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "http://backend:8000");
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/auth/:path*", destination: `${backend}/auth/:path*` }
    ];
  }
};

export default nextConfig;
