import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { Pattern } from "./types";

export type PatternView = { kind: "loading" } | { kind: "ok"; pattern: Pattern } | { kind: "error" };

// Asks for the typical day of one place: the average level of each hour of the last 28 days.
export async function fetchPattern(
  id: number,
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<Exclude<PatternView, { kind: "loading" }>> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/locations/{id}/pattern", {
      params: { path: { id } },
      signal,
    });
    return response.ok && Array.isArray(data?.hours) ? data : null;
  });
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", pattern: found };
}
