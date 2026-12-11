import { expect, test, vi } from "vitest";
import { apiUrl, distDir } from "../lib/settings";

// spec: WEB-5
test("the default", () => expect(apiUrl({})).toBe("http://127.0.0.1:8000"));

// spec: WEB-5
test("an empty value gives the default", () => expect(apiUrl({ API_URL: "" })).toBe("http://127.0.0.1:8000"));

test("a link is used", () => expect(apiUrl({ API_URL: "https://api.example.com" })).toBe("https://api.example.com"));

// spec: WEB-5
test("a bad value names the setting", () =>
  expect(() => apiUrl({ API_URL: "not-a-link" })).toThrow(/API_URL/));

// spec: WEB-5
test("a link that is not http or https names the setting", () =>
  expect(() => apiUrl({ API_URL: "ftp://example.com" })).toThrow(/API_URL/));

// spec: WEB-5
test("trailing slashes are removed", () =>
  expect(apiUrl({ API_URL: "http://localhost:9000//" })).toBe("http://localhost:9000"));

test("without an argument it reads the process environment", () => {
  vi.stubEnv("API_URL", "http://localhost:9001");
  try {
    expect(apiUrl()).toBe("http://localhost:9001");
  } finally {
    vi.unstubAllEnvs();
  }
});

// spec: WEB-6
test("the build folder is .next unless NEXT_DIST_DIR says otherwise", () => {
  expect(distDir({})).toBe(".next");
  expect(distDir({ NEXT_DIST_DIR: ".next-proxy-check" })).toBe(".next-proxy-check");
});
