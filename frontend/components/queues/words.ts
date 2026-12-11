import { STRINGS, type Strings } from "./strings";
import type { Kind, Pattern } from "./types";

export function levelWords(kind: Kind, t: Strings = STRINGS.en): readonly [string, string, string, string] {
  return kind === "queue" ? t.queueWords : t.crowdWords;
}

// A level that is not a whole number from 1 to 4 (or none) is "no recent reports".
export function statusWords(kind: Kind, level: number | null, t: Strings = STRINGS.en): string {
  if (level === null || !Number.isInteger(level)) return t.noReports;
  return levelWords(kind, t)[level - 1] ?? t.noReports;
}

// "3 reports, 4 min ago". Under a minute, in the future, or unreadable: "just now".
export function reportSummary(
  count: number,
  lastAt: string | null,
  now: Date,
  t: Strings = STRINGS.en,
): string {
  if (count <= 0 || lastAt === null) return "";
  const minutes = Math.floor((now.getTime() - new Date(lastAt).getTime()) / 60000);
  const when = Number.isFinite(minutes) && minutes >= 1 ? t.minAgo(minutes) : t.justNow;
  return `${t.reports(count)}, ${when}`;
}

const MIN_REPORTS = 3; // an hour with fewer reports says nothing

// What the typical day says now: busy or quiet at this hour, and the best hour to go.
export function patternSummary(pattern: Pattern): { usually: "busy" | "quiet" | null; best: number | null } {
  const now = pattern.hours.find((item) => item.hour === pattern.now_hour);
  let usually: "busy" | "quiet" | null = null;
  if (now?.average != null && now.report_count >= MIN_REPORTS) {
    if (now.average >= 2.5) usually = "busy";
    else if (now.average <= 1.5) usually = "quiet";
  }
  let best: number | null = null;
  let lowest = Infinity;
  for (const item of pattern.hours) {
    if (item.average !== null && item.report_count >= MIN_REPORTS && item.average < lowest) {
      lowest = item.average;
      best = item.hour;
    }
  }
  return { usually, best };
}
