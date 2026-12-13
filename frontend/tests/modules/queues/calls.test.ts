import { expect, test } from "vitest";
import { fetchLeastBusy } from "../../../components/queues/fetchLeastBusy";
import { fetchLocations } from "../../../components/queues/fetchLocations";
import { submitReport } from "../../../components/queues/submitReport";
import { sample } from "./sample";
import { result } from "./stub";

type Seen = { url: string; init?: RequestInit };
const answer = (body: unknown, status = 200, seen: Seen[] = []) => async (
  url: string,
  init?: RequestInit,
) => {
  seen.push({ url, init });
  return new Response(JSON.stringify(body), { status });
};
const refused = async (): Promise<Response> => {
  throw new TypeError("refused");
};
const never = (_url: string, init?: RequestInit) =>
  new Promise<Response>((_resolve, reject) =>
    init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))),
  );

// spec: QUEUE-12, QUEUE-16
test("the list asks for the category, and All asks for none", async () => {
  const seen: Seen[] = [];
  const found = await fetchLocations("dining", answer([sample()], 200, seen));
  expect(found).toEqual({ kind: "ok", locations: [sample()] });
  await fetchLocations("all", answer([], 200, seen));
  expect(seen.map((s) => s.url)).toEqual(["/api/queues/locations?category=dining", "/api/queues/locations"]);
});

// spec: QUEUE-15, QUEUE-16
test("the least busy place asks for the category, and gives the place or none", async () => {
  const seen: Seen[] = [];
  const found = await fetchLeastBusy("sports", answer({ location: sample() }, 200, seen));
  expect(found).toEqual({ kind: "ok", location: sample() });
  expect(seen[0]?.url).toBe("/api/queues/least-busy?category=sports");
  expect(await fetchLeastBusy("all", answer({ location: null }))).toEqual({ kind: "ok", location: null });
});

// spec: QUEUE-14
test("a report is a POST with the level as JSON, and gives the status, the points and the profile", async () => {
  const seen: Seen[] = [];
  const body = result(sample({ id: 7, level: 3 }));
  const sent = await submitReport(7, 3, answer(body, 201, seen));
  expect(sent).toEqual({ kind: "ok", result: body });
  expect(seen[0]?.url).toBe("/api/queues/locations/7/reports");
  expect(seen[0]?.init?.method).toBe("POST");
  expect(seen[0]?.init?.body).toBe('{"level":3}');
});

// spec: QUEUE-75
test("a report sends the wait only when there is one", async () => {
  const seen: Seen[] = [];
  await submitReport(7, 3, answer(result(sample({ id: 7 })), 201, seen), 5000, 20);
  await submitReport(7, 3, answer(result(sample({ id: 7 })), 201, seen));
  expect(seen[0]?.init?.body).toBe('{"level":3,"wait_minutes":20}');
  expect(seen[1]?.init?.body).toBe('{"level":3}');
});

// spec: QUEUE-52
test("a report refused with 401 asks to sign in", async () => {
  expect(await submitReport(7, 3, answer({ detail: "x" }, 401))).toEqual({ kind: "signin" });
});

// spec: QUEUE-53
test("a report refused with 429 gives the seconds to wait", async () => {
  const slow = async () => new Response("{}", { status: 429, headers: { "Retry-After": "75" } });
  expect(await submitReport(7, 3, slow)).toEqual({ kind: "wait", seconds: 75 });
  const noHeader = async () => new Response("{}", { status: 429 });
  expect(await submitReport(7, 3, noHeader)).toEqual({ kind: "wait", seconds: 300 });
});

// spec: QUEUE-18
test.each([500, 404, 422])("an answer %i gives error", async (status) => {
  expect(await fetchLocations("all", answer([], status))).toEqual({ kind: "error" });
  expect(await fetchLeastBusy("all", answer({ location: null }, status))).toEqual({ kind: "error" });
  expect(await submitReport(1, 2, answer(result(sample()), status))).toEqual({ kind: "error" });
});

// spec: QUEUE-18
test("a refused call gives error", async () => {
  expect(await fetchLocations("all", refused)).toEqual({ kind: "error" });
  expect(await fetchLeastBusy("all", refused)).toEqual({ kind: "error" });
  expect(await submitReport(1, 2, refused)).toEqual({ kind: "error" });
});

// spec: QUEUE-18
test("no answer within the limit gives error", async () => {
  expect(await fetchLocations("all", never, 20)).toEqual({ kind: "error" });
  expect(await fetchLeastBusy("all", never, 20)).toEqual({ kind: "error" });
  expect(await submitReport(1, 2, never, 20)).toEqual({ kind: "error" });
});

// spec: QUEUE-18
test("an answer that is not the expected shape gives error", async () => {
  expect(await fetchLocations("all", answer({ nope: true }))).toEqual({ kind: "error" });
  expect(await fetchLeastBusy("all", answer([]))).toEqual({ kind: "error" });
  expect(await submitReport(1, 2, answer({}, 201))).toEqual({ kind: "error" });
});
