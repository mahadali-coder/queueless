import createClient, { type ClientOptions } from "openapi-fetch";
import type { paths } from "./schema";

// The client of the backend API. The types come from backend/openapi.json (make api-client).
// "/api" is rewritten to the backend in next.config.ts.
// A Request needs a full address, so the address of this page goes in front of "/api".
// Every route uses this function, so none of them repeats that.
export function apiClient(options: Omit<ClientOptions, "baseUrl"> = {}) {
  return createClient<paths>({ ...options, baseUrl: `${globalThis.location.origin}/api` });
}
