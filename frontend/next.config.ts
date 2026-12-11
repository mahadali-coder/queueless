import type { NextConfig } from "next";
import { apiUrl, distDir } from "./lib/settings";

const config: NextConfig = {
  // The repository has its own AGENTS.md. Next.js must not write one.
  agentRules: false,
  distDir: distDir(),
  async rewrites() {
    return [
      // The alert route is for the backend only: the proxy leaves it out (it answers 404), and
      // the backend refuses a request that carries the proxy's forwarding header.
      { source: "/api/:path((?!ops/alerts$).*)", destination: `${apiUrl()}/:path` },
    ];
  },
};

export default config;
