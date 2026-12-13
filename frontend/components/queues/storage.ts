import type { Lang } from "./strings";
import type { LocationStatus } from "./types";

// What this browser keeps: the language, how many reports it sent, the places it watches.
export const KEYS = {
  lang: "queueless.lang",
  reports: "queueless.reports",
  watched: "queueless.watched",
  theme: "queueless.theme",
} as const;

export function parseLang(raw: string | null): Lang {
  return raw === "tr" ? "tr" : "en";
}

export function parseCount(raw: string | null): number {
  return raw !== null && /^\d+$/.test(raw) ? Number(raw) : 0;
}

export function parseWatched(raw: string | null): number[] {
  if (raw === null) return [];
  try {
    const found: unknown = JSON.parse(raw);
    if (!Array.isArray(found)) return [];
    return found.filter((id): id is number => Number.isInteger(id) && id > 0);
  } catch {
    return [];
  }
}

export function helperLevel(count: number): "newcomer" | "helper" | "hero" {
  if (count >= 20) return "hero";
  return count >= 5 ? "helper" : "newcomer";
}

// The watched places that are quiet (level 1 or 2) now and were not before: from a higher level,
// or from no level. The first answer, with nothing before it, is no change.
export function becameQuiet(
  before: LocationStatus[] | null,
  after: LocationStatus[],
  watched: number[],
): LocationStatus[] {
  if (before === null) return [];
  return after.filter((place) => {
    if (!watched.includes(place.id)) return false;
    const was = before.find((old) => old.id === place.id);
    const quietNow = place.level === 1 || place.level === 2;
    return was !== undefined && quietNow && (was.level === null || was.level > 2);
  });
}
