import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { LeaderboardEntry } from "./types";

export type LeaderboardView = { kind: "loading" } | { kind: "ok"; entries: LeaderboardEntry[] } | { kind: "error" };

// The best 10 of this week or of all time.
export async function fetchLeaderboard(
  period: "week" | "all",
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<Exclude<LeaderboardView, { kind: "loading" }>> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/leaderboard", { params: { query: { period } }, signal });
    return response.ok && Array.isArray(data) ? data : null;
  });
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", entries: found };
}
