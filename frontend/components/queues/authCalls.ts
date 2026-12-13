import type { Fetch } from "../../lib/health";
import { callApi } from "./callApi";
import type { Profile } from "./types";

const real: Fetch = (url, init) => fetch(url, init);

export type SignUpView =
  | { kind: "ok"; profile: Profile; recoveryCode: string }
  | { kind: "taken" }
  | { kind: "invalid" }
  | { kind: "error" };
export type SignInView =
  | { kind: "ok"; profile: Profile }
  | { kind: "wrong" }
  | { kind: "locked" }
  | { kind: "error" };

// Makes an account (and signs in). The password goes only in the body of this one call.
export async function signUp(username: string, password: string, get: Fetch = real, timeoutMs = 5000): Promise<SignUpView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.POST("/queues/auth/signup", { body: { username, password }, signal });
    if (response.status === 409) return "taken" as const;
    if (response.status === 422) return "invalid" as const;
    return response.ok && typeof data?.profile?.username === "string" ? data : null;
  });
  if (found === "taken" || found === "invalid") return { kind: found };
  if (found === "error" || found === null) return { kind: "error" };
  return { kind: "ok", profile: found.profile, recoveryCode: found.recovery_code };
}

export async function signIn(username: string, password: string, get: Fetch = real, timeoutMs = 5000): Promise<SignInView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.POST("/queues/auth/login", { body: { username, password }, signal });
    if (response.status === 401) return "wrong" as const;
    if (response.status === 429) return "locked" as const;
    return response.ok && typeof data?.username === "string" ? data : null;
  });
  if (found === "wrong" || found === "locked") return { kind: found };
  return found === "error" || found === null ? { kind: "error" } : { kind: "ok", profile: found };
}

export async function signOut(get: Fetch = real, timeoutMs = 5000): Promise<{ kind: "ok" } | { kind: "error" }> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    // The header is one only our own pages can send: another site cannot sign a person out.
    const { response } = await api.POST("/queues/auth/logout", { headers: { "X-QueueLess": "1" }, signal });
    return response.ok;
  });
  return found === true ? { kind: "ok" } : { kind: "error" };
}

export type RecoverView =
  | { kind: "ok"; profile: Profile; recoveryCode: string }
  | { kind: "wrong" }
  | { kind: "locked" }
  | { kind: "invalid" }
  | { kind: "error" };

// Sets a new password with the recovery code; the answer has the new code, shown once.
export async function recover(
  username: string,
  recoveryCode: string,
  newPassword: string,
  get: Fetch = real,
  timeoutMs = 5000,
): Promise<RecoverView> {
  const found = await callApi(get, timeoutMs, async (api, signal) => {
    const { data, response } = await api.POST("/queues/auth/recover", {
      body: { username, recovery_code: recoveryCode, new_password: newPassword },
      signal,
    });
    if (response.status === 401) return "wrong" as const;
    if (response.status === 429) return "locked" as const;
    if (response.status === 422) return "invalid" as const;
    return response.ok && typeof data?.profile?.username === "string" ? data : null;
  });
  if (found === "wrong" || found === "locked" || found === "invalid") return { kind: found };
  if (found === "error" || found === null) return { kind: "error" };
  return { kind: "ok", profile: found.profile, recoveryCode: found.recovery_code };
}
