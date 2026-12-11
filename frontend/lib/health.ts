import { apiClient } from "./api/client";

export type HealthView =
  | { kind: "loading" }
  | { kind: "ok"; status: string }
  | { kind: "empty" }
  | { kind: "error" };

export type Fetch = (url: string, init?: RequestInit) => Promise<Response>;

// Asks the backend, through the rewrite in next.config.ts, if it is up.
export async function fetchHealth(
  get: Fetch = (url, init) => fetch(url, init),
  timeoutMs = 5000,
): Promise<HealthView> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    // The client gets a Request. `get` is handed the path, as before: /api/health.
    const api = apiClient({
      fetch: (request) => get(new URL(request.url).pathname, { signal: request.signal }),
    });
    const { data, response } = await api.GET("/health", { signal: controller.signal });
    if (!response.ok) return { kind: "error" };
    const status: unknown = data?.status;
    return typeof status === "string" ? { kind: "ok", status } : { kind: "empty" };
  } catch {
    return { kind: "error" };
  } finally {
    clearTimeout(timer);
  }
}
