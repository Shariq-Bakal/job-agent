import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Component and helper tests (jsdom = a fake browser in Node). Playwright tests live in tests/e2e.
export default defineConfig({
  plugins: [react()],
  // Next.js lets .js files contain JSX: tell Vite to read them that way too.
  oxc: { include: /\.(js|jsx)$/, exclude: [], lang: "jsx", jsx: { runtime: "automatic" } },
  resolve: { alias: { "@": fileURLToPath(new URL("./", import.meta.url)) } },
  test: {
    environment: "jsdom",
    include: ["tests/unit/**/*.test.{js,jsx}"],
    setupFiles: ["tests/unit/setup.js"],
    restoreMocks: true,
  },
});
