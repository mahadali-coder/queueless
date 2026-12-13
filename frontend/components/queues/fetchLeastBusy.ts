import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { CategoryChoice, LocationStatus } from "./types";

export type LeastBusyView =
  | { kind: "loading" }
  | { kind: "ok"; location: LocationStatus | null }
  | { kind: "error" };

// Asks the backend for the least busy place, in one category or in all of them.
export async function fetchLeastBusy(
  category: CategoryChoice,
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<Exclude<LeastBusyView, { kind: "loading" }>> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const query = category === "all" ? {} : { category };
    const { data, response } = await api.GET("/queues/least-busy", { params: { query }, signal });
    return response.ok && data !== undefined && "location" in data ? data : null;
  });
  return found === "error" || found === null
    ? { kind: "error" }
    : { kind: "ok", location: found.location ?? null };
}
