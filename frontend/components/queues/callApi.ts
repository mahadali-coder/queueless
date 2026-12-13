import { apiClient } from "../../lib/api/client";
import type { Fetch } from "../../lib/health";

type Api = ReturnType<typeof apiClient>;

// Runs one call of the typed client through `get`, and gives "error" for a refused call or no
// answer within `timeoutMs`. `get` is handed the path with its query string, and the method,
// headers and body of the request (the health call sends only the path).
export async function callApi<R>(
  get: Fetch,
  timeoutMs: number,
  run: (api: Api, signal: AbortSignal) => Promise<R>,
): Promise<R | "error"> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const api = apiClient({
      fetch: async (request) => {
        const url = new URL(request.url);
        const hasBody = request.method !== "GET" && request.method !== "HEAD";
        return get(url.pathname + url.search, {
          method: request.method,
          headers: request.headers,
          body: hasBody ? await request.text() : undefined,
          signal: request.signal,
        });
      },
    });
    return await run(api, controller.signal);
  } catch {
    return "error";
  } finally {
    clearTimeout(timer);
  }
}
