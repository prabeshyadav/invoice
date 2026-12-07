import type { NextConfig } from "next";

// Cache Components hang on Cloudflare Workers (their setTimeout differs from
// Node's, and OpenNext doesn't fully support them yet). Nothing here uses
// "use cache", so the Cloudflare build (npm run deploy) just turns them off.
const onCloudflare = process.env.NEXT_TARGET === "cloudflare";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: !onCloudflare,
  partialPrefetching: !onCloudflare,
  // Lean self-hosted image: `server.js` + minimal deps (see Dockerfile).
  output: "standalone",
  // Django requires trailing slashes (/api/customers/); don't let Next.js
  // strip them with 308 redirects. API proxying is handled by
  // app/api/[...slug]/route.ts instead of rewrites (which drop the slash).
  skipTrailingSlashRedirect: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
