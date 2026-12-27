import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Old addresses keep working
  async redirects() {
    const moved = {
      "/explore": "/knowledge",
      "/memory": "/review",
      "/playground": "/ask",
      "/graph": "/map",
      "/connect": "/settings/agents",
      "/projects": "/settings",
      "/workspaces": "/settings/people",
      "/analytics": "/settings/usage",
      "/account": "/settings/account",
    };
    return Object.entries(moved).map(([source, destination]) => ({ source, destination, permanent: false }));
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Strict-Transport-Security", value: "max-age=31536000" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
