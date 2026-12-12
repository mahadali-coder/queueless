import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { CategoryInsight } from "./types";

export type InsightsView = { kind: "loading" } | { kind: "ok"; items: CategoryInsight[] } | { kind: "error" };

// For each category, when it is busiest and quietest, from the last 28 days.
export async function fetchInsights(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<Exclude<InsightsView, { kind: "loading" }>> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/insights", { signal });
    return response.ok && Array.isArray(data) ? data : null;
  });
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", items: found };
}
