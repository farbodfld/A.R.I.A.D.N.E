/** The browser only talks to the web origin; /api/* is proxied to the FastAPI service.
 *  Same origin means session cookies work without CORS tricks on every deployment profile. */
const apiUrl = process.env.ARIADNE_API_URL || "http://localhost:8000";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
};

export default nextConfig;
