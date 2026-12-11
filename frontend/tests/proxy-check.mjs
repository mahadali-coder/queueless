// Proves, on the BUILT frontend, that no spelling of /api/ops/alerts reaches the backend
// through the proxy. Ports come from the environment (WEB_PORT, API_PORT), chosen and reserved
// by the caller: factory/scripts/proxy_check.py (make proxy-check) or the gate (product_check.py).
// The build goes to its own folder, and the files that `next build` rewrites are put back.
// spec: OPS-9
import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";

const web = Number(process.env.WEB_PORT);
const api = Number(process.env.API_PORT);
if (!web || !api) {
  console.error("proxy-check: WEB_PORT and API_PORT are needed (run: make proxy-check)");
  process.exit(2);
}
const dist = ".next-proxy-check";
const env = { ...process.env, API_URL: `http://127.0.0.1:${api}`, NEXT_DIST_DIR: dist,
  NEXT_TELEMETRY_DISABLED: "1" };

// `next build` rewrites these two files; both are put back at the end.
const kept = Object.fromEntries(["tsconfig.json", "next-env.d.ts"]
  .filter((name) => existsSync(name)).map((name) => [name, readFileSync(name)]));
function putBack() {
  rmSync(dist, { recursive: true, force: true });
  for (const [name, content] of Object.entries(kept)) writeFileSync(name, content);
}

// The header the proxy adds to every request it forwards; the backend refuses the alert route
// when it is present (test_alert_route_refuses_proxied_requests).
const FORWARD = "x-forwarded-host";
const seen = [];
const fake = http.createServer((req, res) => {
  seen.push({ path: req.url, headers: Object.keys(req.headers) });
  req.resume();
  res.statusCode = 204;
  res.end();
});

function send(path, method = "POST") {
  // A raw request line: fetch() would tidy the odd spellings.
  return new Promise((resolve) => {
    const socket = net.connect(web, "127.0.0.1", () => {
      socket.write(`${method} ${path} HTTP/1.1\r\nHost: 127.0.0.1:${web}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n`);
    });
    let text = "";
    socket.on("data", (d) => (text += d));
    socket.on("close", () => resolve(text.split(" ")[1] ?? "none"));
    socket.on("error", () => resolve("error"));
    // A held connection fails the check; it never hangs the gate.
    socket.setTimeout(10_000, () => {
      socket.destroy();
      resolve("timeout");
    });
  });
}

// Two lists. STOPPED: the rewrite must answer these itself; they must never reach the backend,
// with or without the header. THROUGH: Next.js matches the encoded path and forwards them
// (always with x-forwarded-host); the backend then refuses the alert route (404, see
// test_alert_route_refuses_proxied_requests, also over 2 KB).
const stopped = ["/api/ops/alerts", "/api/OPS/alerts", "/api/ops/ALERTS", "/api/ops/../ops/alerts",
  "/api/ops/%2e%2e/ops/alerts", "/api/ops/%2E/alerts", "/api/ops/./alerts", "/api/ops/alerts/", "//api/ops/alerts", "/api//ops/alerts",
  "/api/./ops/alerts"];
const through = ["/api/ops/%61lerts", "/api/ops/al%65rts", "/api/%6Fps/alerts",
  "/api/ops%2Falerts", "/api/ops%2falerts", "/api/ops/alerts%2F", "/api/ops/alerts%2f",
  "/api/ops/%2561lerts", "/api/ops%252Falerts", "/api/ops/alerts.", "/api/ops/alerts;",
  "/api/ops/alerts;x", "/api/ops/alerts%00", "/api/ops/alerts%20", "/api/ops/alerts%09",
  "/api/ops/alerts%0a", "/api/ops%5Calerts", "/api/ops/%EF%BD%81lerts", "/api/ops/alerts%3F",
  "/api/ops/alerts%23"];
const methods = ["POST", "GET", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"];

let failed = false;
let exitCode = 1;
let next;
// An interrupted run puts the files back too.
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    if (next) next.kill();
    putBack();
    process.exit(130);
  });
}
try {
  const build = spawnSync("pnpm", ["--config.ignore-pnpmfile=true", "exec", "next", "build"],
    { env, stdio: "inherit" });
  if (build.status !== 0) {
    failed = true;
    exitCode = 2;
    throw new Error("build failed");
  }
  await new Promise((r) => fake.listen(api, "127.0.0.1", r));
  next = spawn("pnpm", ["--config.ignore-pnpmfile=true", "exec", "next", "start",
    "--hostname", "127.0.0.1", "--port", String(web)], { env, stdio: "ignore" });
  for (let i = 0; i < 60; i++) {
    if (await send("/api/ops/feedback") !== "error") break;
    await new Promise((r) => setTimeout(r, 500));
  }
  for (const [list, mustStop] of [[stopped, true], [through, false]]) {
    for (const path of list) {
      for (const method of methods) {
        seen.length = 0;
        const code = await send(path, method);
        if (mustStop && seen.length) {
          console.log("FAIL: reached the backend:", method, path, code);
          failed = true;
        }
        for (const r of seen) {
          if (!r.headers.includes(FORWARD)) {
            console.log("FAIL: reached the backend without", FORWARD + ":", method, path, r.path);
            failed = true;
          }
        }
        console.log(mustStop ? "stopped" : "through", method, path, code, "backend saw", seen.length);
      }
    }
  }
  seen.length = 0;
  await send("/api/ops/feedback");
  if (!seen.some((r) => r.path === "/ops/feedback")) {
    console.log("FAIL: /api/ops/feedback no longer reaches the backend as /ops/feedback");
    failed = true;
  }
  console.log("forwarding header names seen:", [...new Set(seen.flatMap((r) => r.headers))].sort().join(" "));
} catch (error) {
  failed = true;
  console.log("proxy-check:", error instanceof Error ? error.message : error);
} finally {
  if (next) next.kill();
  fake.close();
  putBack();
}
process.exit(failed ? exitCode : 0);
