/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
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
