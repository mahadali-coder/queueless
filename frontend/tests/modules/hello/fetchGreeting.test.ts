import { expect, test } from "vitest";
import { fetchGreeting } from "../../../components/hello/fetchGreeting";

const answer = (body: unknown, status = 200) => async () =>
  new Response(JSON.stringify(body), { status });

// spec: HELLO-6
test("a message gives ok", async () => {
  expect(await fetchGreeting(answer({ message: "Hello, world!" }))).toEqual({
    kind: "ok",
    message: "Hello, world!",
  });
});

// spec: HELLO-7
test("it asks for /api/hello and sends no name", async () => {
  const seen: string[] = [];
  await fetchGreeting(async (url) => {
    seen.push(url);
    return new Response(JSON.stringify({ message: "Hello, world!" }));
  });
  expect(seen).toEqual(["/api/hello"]);
});

// spec: HELLO-8
test("an answer without a message gives empty", async () => {
  expect(await fetchGreeting(answer({}))).toEqual({ kind: "empty" });
});

// spec: HELLO-8
test("a message that is not text gives empty", async () => {
  expect(await fetchGreeting(answer({ message: 5 }))).toEqual({ kind: "empty" });
});

// spec: HELLO-8
test.each([500, 404])("an answer %i gives error", async (status) => {
  expect(await fetchGreeting(answer({ message: "Hello, world!" }, status))).toEqual({
    kind: "error",
  });
});

// spec: HELLO-8
test("a refused call gives error", async () => {
  const refused = async (): Promise<Response> => {
    throw new TypeError("refused");
  };
  expect(await fetchGreeting(refused)).toEqual({ kind: "error" });
});

// spec: HELLO-8
test("no answer within the limit gives error", async () => {
  const never = (_url: string, init?: RequestInit) =>
    new Promise<Response>((_resolve, reject) =>
      init?.signal?.addEventListener("abort", () => reject(new Error("aborted"))),
    );
  expect(await fetchGreeting(never, 20)).toEqual({ kind: "error" });
});
