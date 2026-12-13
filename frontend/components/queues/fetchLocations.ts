import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { CategoryChoice, LocationStatus } from "./types";

export type LocationsView = { kind: "ok"; locations: LocationStatus[] } | { kind: "error" };

// Asks the backend for the places, all of them or one category, through the rewrite in
// next.config.ts.
export async function fetchLocations(
  category: CategoryChoice,
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<LocationsView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const query = category === "all" ? {} : { category };
    const { data, response } = await api.GET("/queues/locations", { params: { query }, signal });
    return response.ok && Array.isArray(data) ? data : null;
  });
  return found === "error" || found === null
    ? { kind: "error" }
    : { kind: "ok", locations: found };
}
