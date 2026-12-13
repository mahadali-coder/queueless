import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { ReportResult } from "./types";

export type ReportOutcome =
  | { kind: "ok"; result: ReportResult }
  | { kind: "signin" } // no session (401)
  | { kind: "wait"; seconds: number } // the same place less than 5 minutes ago (429)
  | { kind: "error" };

const WAIT_FALLBACK = 300; // the whole limit, when the answer does not say

// Sends one report (a level from 1 to 4) for one place, as the signed-in user.
export async function submitReport(
  id: number,
  level: number,
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
  waitMinutes: number | null = null,
): Promise<ReportOutcome> {
  const sent = await callApi<ReportOutcome>(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.POST("/queues/locations/{id}/reports", {
      params: { path: { id } },
      body: waitMinutes === null ? { level } : { level, wait_minutes: waitMinutes },
      signal,
    });
    if (response.status === 401) return { kind: "signin" };
    if (response.status === 429) {
      const seconds = Number(response.headers.get("Retry-After"));
      return { kind: "wait", seconds: Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds) : WAIT_FALLBACK };
    }
    return response.ok && typeof data?.location?.id === "number"
      ? { kind: "ok", result: data }
      : { kind: "error" };
  });
  return sent === "error" ? { kind: "error" } : sent;
}
