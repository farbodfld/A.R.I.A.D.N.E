/** The browser only talks to the web origin; /api/* is proxied to the FastAPI service.
 *  Same origin means session cookies work without CORS tricks on every deployment profile. */
const apiUrl = process.env.ARIADNE_API_URL || "http://localhost:8000";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  experimental: {
    // Uploads pass through this proxy: allow more than the API's own limit (ARIADNE_MAX_UPLOAD_MB, default 15)
    // so the API, not the proxy, answers with a clear message for a file that is too large.
    proxyClientMaxBodySize: "40mb",
    // Reading a CV or writing a document with Claude can take a few minutes.
    proxyTimeout: 300_000,
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }];
  },
};

export default nextConfig;
