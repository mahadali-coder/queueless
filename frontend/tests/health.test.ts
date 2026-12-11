import { expect, test } from "vitest";
import { fetchHealth } from "../lib/health";

const answer = (body: unknown, status = 200) => async () =>
  new Response(JSON.stringify(body), { status });

// spec: WEB-1
test("a status gives ok", async () => {
  expect(await fetchHealth(answer({ status: "ok" }))).toEqual({ kind: "ok", status: "ok" });
});

// spec: WEB-3
test("an answer without a status gives empty", async () => {
  expect(await fetchHealth(answer({}))).toEqual({ kind: "empty" });
});

// spec: WEB-3
test("a status that is not text gives empty", async () => {
  expect(await fetchHealth(answer({ status: 5 }))).toEqual({ kind: "empty" });
});

// spec: WEB-2
test.each([500, 404])("an answer %i gives error", async (status) => {
  expect(await fetchHealth(answer({ status: "ok" }, status))).toEqual({ kind: "error" });
});

// spec: WEB-2
test("a refused call gives error", async () => {
  const refused = async (): Promise<Response> => {
    throw new TypeError("refused");
  };
  expect(await fetchHealth(refused)).toEqual({ kind: "error" });
});

// spec: WEB-2
test("a body that is not JSON gives error", async () => {
  expect(await fetchHealth(async () => new Response("<html>"))).toEqual({ kind: "error" });
});

// spec: WEB-2
test("no answer within the limit gives error", async () => {
  const never = (_url: string, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) =>
      init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))),
    );
  expect(await fetchHealth(never, 20)).toEqual({ kind: "error" });
});

// spec: WEB-4
test("it asks /api/health", async () => {
  let asked = "";
  await fetchHealth(async (url) => {
    asked = url;
    return new Response("{}");
  });
  expect(asked).toBe("/api/health");
});
