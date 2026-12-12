/** @type {import('next').NextConfig} */
const nextConfig = {
  // The Playwright tests run a second dev server next to the live one: it needs its own folder.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  cacheComponents: true,
  devIndicators: false, // no "N" badge over the pages (and in the screenshots)
  partialPrefetching: true,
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
