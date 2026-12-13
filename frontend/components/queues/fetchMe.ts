import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { Profile } from "./types";

export type MeView = { kind: "in"; profile: Profile } | { kind: "out" } | { kind: "error" };

// Asks who is signed in: the profile, or "out" for no session (401).
export async function fetchMe(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<MeView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.GET("/queues/auth/me", { signal });
    if (response.status === 401) return "out" as const;
    return response.ok && typeof data?.username === "string" ? data : null;
  });
  if (found === "error" || found === null) return { kind: "error" };
  return found === "out" ? { kind: "out" } : { kind: "in", profile: found };
}
