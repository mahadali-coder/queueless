import type { Kind } from "./types";

const QUEUE = ["No line", "Short", "Long", "Very long"] as const;
const CROWD = ["Plenty of space", "Some space", "Busy", "Full"] as const;

export function levelWords(kind: Kind): readonly [string, string, string, string] {
  return kind === "queue" ? QUEUE : CROWD;
}

// A level that is not a whole number from 1 to 4 (or none) is "no recent reports".
export function statusWords(kind: Kind, level: number | null): string {
  const none = "No recent reports";
  if (level === null || !Number.isInteger(level)) return none;
  return levelWords(kind)[level - 1] ?? none;
}

// "3 reports, 4 min ago". Under a minute, in the future, or unreadable: "just now".
export function reportSummary(count: number, lastAt: string | null, now: Date): string {
  if (count <= 0 || lastAt === null) return "";
  const minutes = Math.floor((now.getTime() - new Date(lastAt).getTime()) / 60000);
  const when = Number.isFinite(minutes) && minutes >= 1 ? `${minutes} min ago` : "just now";
  return `${count} ${count === 1 ? "report" : "reports"}, ${when}`;
}
