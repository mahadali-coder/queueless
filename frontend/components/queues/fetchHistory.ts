import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { HistoryItem } from "./types";

export type HistoryView = { kind: "loading" } | { kind: "ok"; items: HistoryItem[] } | { kind: "error" };

// The last 10 reports of the signed-in user: the place, the points and the time.
export async function fetchHistory(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<Exclude<HistoryView, { kind: "loading" }>> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/auth/history", { signal });
    return response.ok && Array.isArray(data) ? data : null;
  });
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", items: found };
}
