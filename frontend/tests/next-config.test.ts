import { expect, test } from "vitest";
import config from "../next.config";

// Next.js reads a rewrite's source as path-to-regexp; this is the same match for the rule used here.
async function rewritten(path: string): Promise<boolean> {
  const rules = (await config.rewrites!()) as { source: string }[];
  return rules.some(({ source }) => {
    const pattern = source
      .replace(":path((?!ops/alerts$).*)", "(?!ops/alerts$).*")
      .replace(":path*", ".*");
    return new RegExp(`^${pattern}$`).test(path);
  });
}

// spec: OPS-9
test("the alert route is not forwarded", async () => {
  expect(await rewritten("/api/ops/alerts")).toBe(false);
});

// spec: OPS-9
test("the other routes still are", async () => {
  for (const path of ["/api/ops/feedback", "/api/health/ready", "/api/health", "/api/ops/alerts2"]) {
    expect(await rewritten(path)).toBe(true);
  }
});

// spec: WEB-4
test("a forwarded path keeps its name after /api", async () => {
  const rules = (await config.rewrites!()) as { destination: string }[];
  expect(rules.map((rule) => rule.destination.endsWith("/:path"))).toEqual([true]);
});
