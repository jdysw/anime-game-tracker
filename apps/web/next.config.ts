import type { NextConfig } from "next";

const config: NextConfig = {
  async rewrites() {
    const configured = process.env.TRACKER_API_URL;
    if (process.env.VERCEL && !configured) {
      throw new Error("Set TRACKER_API_URL to the HTTPS API origin before deploying to Vercel.");
    }
    const url = new URL(configured ?? "http://127.0.0.1:8000");
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.search || url.hash
        || (process.env.VERCEL && url.protocol !== "https:")) {
      throw new Error("TRACKER_API_URL must be an HTTP(S) URL without credentials, query, or fragment.");
    }
    const api = url.href.replace(/\/+$/, "");
    return [{ source: "/backend/:path*", destination: api + "/:path*" }];
  },
};

export default config;
