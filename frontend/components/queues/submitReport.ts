import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { LocationStatus } from "./types";

export type ReportResult = { kind: "ok"; location: LocationStatus } | { kind: "error" };

// Sends one report (a level from 1 to 4) for one place and gives the place's new status.
export async function submitReport(
  id: number,
  level: number,
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<ReportResult> {
  const sent = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.POST("/queues/locations/{id}/reports", {
      params: { path: { id } },
      body: { level },
      signal,
    });
    return response.ok && typeof data?.id === "number" ? data : null;
  });
  return sent === "error" || sent === null ? { kind: "error" } : { kind: "ok", location: sent };
}
