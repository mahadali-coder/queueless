import { apiClient } from "../../lib/api/client";
import type { Fetch } from "../../lib/health";

export type GreetingView =
  | { kind: "loading" }
  | { kind: "ok"; message: string }
  | { kind: "empty" }
  | { kind: "error" };

// Asks the backend for a greeting, through the rewrite in next.config.ts. It sends no name.
export async function fetchGreeting(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<GreetingView> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const api = apiClient({
      fetch: (request) => get(new URL(request.url).pathname, { signal: request.signal }),
    });
    const { data, response } = await api.GET("/hello", { signal: controller.signal });
    if (!response.ok) return { kind: "error" };
    const message: unknown = data?.message;
    return typeof message === "string" ? { kind: "ok", message } : { kind: "empty" };
  } catch {
    return { kind: "error" };
  } finally {
    clearTimeout(timer);
  }
}
