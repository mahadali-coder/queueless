import { vi } from "vitest";
import type { LocationStatus, Profile, ReportResult } from "../../../components/queues/types";

export const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

export function deferred<T>() {
  let resolve: (value: T) => void = () => {};
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

export const BADGES = [
  "first_report", "scout", "early_bird", "lunch_rush", "explorer", "streak_3", "streak_7", "reports_50",
] as const;

export function profile(change: Partial<Profile> = {}): Profile {
  return {
    username: "ayse_k", points: 55, level: "helper", next_level: "regular", points_to_next: 95,
    streak: 3, reports: 7, today_places: 2, daily_goal: 3,
    badges: BADGES.map((id, index) => ({ id, earned: index < 2 })),
    ...change,
  };
}

export function result(location: LocationStatus, points = 15, reasons: ReportResult["earned"]["reasons"] = ["report", "first_of_day"]): ReportResult {
  return { location, earned: { points, reasons }, profile: profile({ points: 55 + points }) };
}

// What the stubbed backend says about the session and the shuttles; a test sets them.
export const state: { me: Profile | null; shuttles: unknown } = { me: null, shuttles: [] };
export function reset() {
  state.me = null;
  state.shuttles = [];
}

// Stubs fetch. `answer` gets "METHOD url" and the init; every call is kept in `calls`. The session
// and the shuttle times are answered here, from `state`.
export function server(answer: (call: string, init?: RequestInit) => Response | Promise<Response>) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const call = `${init?.method ?? "GET"} ${url}`;
    calls.push(call);
    if (call.includes("next-shuttles")) return json(state.shuttles);
    if (call.includes("/auth/me")) return state.me ? json(state.me) : json({ detail: "Not signed in" }, 401);
    return answer(call, init);
  });
  return calls;
}

export const history = (count = 3) =>
  Array.from({ length: count }, (_, index) => ({
    location_id: index + 1, name: ["Main dining hall", "Library", "Şok Market"][index % 3] ?? "x",
    category: "dining", points: 15, created_at: new Date(Date.now() - (index + 1) * 600000 - 30000).toISOString(),
  }));

export const CODE = "ab12-cd34-ef56-0a1b-2c3d";
