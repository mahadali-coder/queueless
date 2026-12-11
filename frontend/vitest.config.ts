import { fileURLToPath } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The paths in the coverage report start at the top of the repository, as the changed-line
// check needs (it compares them with the paths of git).
const top = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    exclude: ["tests/e2e/**", "node_modules/**"],
    coverage: {
      provider: "v8",
      reporter: [["cobertura", { projectRoot: top }]],
      reportsDirectory: "./coverage",
      // Every source file of the frontend is in the report, also one that no test imports.
      // The same files as is_product in factory/scripts/product_paths.py (nine endings):
      // not the tests, the folders that are installed or built or written by a test run, the
      // six settings files at the top (by name), and the generated client. A test of the
      // factory holds the two together.
      include: ["**/*.{ts,tsx,js,jsx,mjs,mts,cts,cjs}"],
      exclude: [
        "tests/**",
        "node_modules/**",
        ".next/**",
        "coverage/**",
        "test-results/**",
        "playwright-report/**",
        "next.config.ts",
        "vitest.config.ts",
        "playwright.config.ts",
        "eslint.config.mjs",
        "vitest.setup.ts",
        "next-env.d.ts",
        "lib/api/schema.d.ts",
      ],
    },
  },
});
