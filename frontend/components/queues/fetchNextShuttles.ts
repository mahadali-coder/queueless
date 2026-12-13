import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { ShuttleNext } from "./types";

export type ShuttlesView = { kind: "ok"; items: ShuttleNext[] } | { kind: "error" };

// Asks for the next departure of each shuttle place.
export async function fetchNextShuttles(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<ShuttlesView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/next-shuttles", { signal });
    return response.ok && Array.isArray(data) ? data : null;
  });
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", items: found };
}
