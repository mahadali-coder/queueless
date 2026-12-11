// The only file that reads the environment. Tests give it an object instead.
const DEFAULT_API_URL = "http://127.0.0.1:8000";

// The folder `next build` writes to; a second build can have its own (.next is the default).
export function distDir(env: Record<string, string | undefined> = process.env): string {
  return env.NEXT_DIST_DIR || ".next";
}

export function apiUrl(env: Record<string, string | undefined> = process.env): string {
  const value = env.API_URL;
  if (!value) return DEFAULT_API_URL;
  let link: URL;
  try {
    link = new URL(value);
  } catch {
    throw new Error("API_URL must be an http or https link");
  }
  if (link.protocol !== "http:" && link.protocol !== "https:") {
    throw new Error("API_URL must be an http or https link");
  }
  return value.replace(/\/+$/, "");
}
