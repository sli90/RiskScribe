import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  basePath: process.env.NEXT_PUBLIC_BASE_PATH ?? "",
  // Silence multi-lockfile workspace root inference when parent dirs have package-lock.json
  turbopack: {
    root: process.cwd(),
  },
};

export default nextConfig;
