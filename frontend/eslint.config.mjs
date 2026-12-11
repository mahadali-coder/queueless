import { readdirSync } from "node:fs";
import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

// The modules with a frontend half. A module has a route group `app/(<name>)`, and its parts
// are in `components/<name>/` and `tests/modules/<name>/`. The list is read from the route
// groups, and every route group counts, whatever its name. So a new module is on it with no
// entry here. Nothing outside a module's own folders may import its components or its pages
// (rule 9 of docs/guides/architecture-rules.md).
const modules = readdirSync(new URL("./app", import.meta.url), { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => /^\((.+)\)$/.exec(entry.name)?.[1])
  .filter((name) => name !== undefined);

const own = (name) => [`components/${name}/**`, `app/(${name})/**`, `tests/modules/${name}/**`];
const noImportOf = (names) => ({
  "no-restricted-imports": [
    "error",
    {
      patterns: names.map((name) => ({
        group: [
          `**/components/${name}`,
          `**/components/${name}/**`,
          `**/app/(${name})/**`,
          // A neighbour folder of another module, as in components/<other>/X.ts.
          `../${name}`,
          `../${name}/**`,
        ],
        message: `The module ${name} is imported only by its own files.`,
      })),
    },
  ],
});
const sources = ["**/*.{ts,tsx,js,jsx,mjs,mts,cts,cjs}"];

export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  globalIgnores([
    ".next/**",
    "node_modules/**",
    "coverage/**",
    "test-results/**",
    "playwright-report/**",
    "next-env.d.ts",
    "lib/api/schema.d.ts",
  ]),
  // A module's own files may not import another module. All other files import no module.
  ...modules.map((name) => ({
    files: own(name),
    rules: noImportOf(modules.filter((other) => other !== name)),
  })),
  { files: sources, ignores: modules.flatMap(own), rules: noImportOf(modules) },
]);
