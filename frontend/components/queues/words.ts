import { STRINGS, type Strings } from "./strings";
import type { Category, CategoryChoice, Kind, LocationStatus, Pattern, Profile } from "./types";
import { CATEGORY_BUTTONS } from "./types";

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

export type Tip = "go_now" | "wait" | "other";

// A short advice from the level and the trend of a place; nothing when there is none to give.
export function tipFor(place: Pick<LocationStatus, "level" | "trend">): Tip | null {
  const { level, trend } = place;
  if (level === null) return null;
  if (level <= 2) return trend === "busier" ? "go_now" : null;
  return trend === "quieter" ? "wait" : "other";
}

const FLOORS = { newcomer: 0, helper: 50, regular: 150, hero: 400, legend: 1000 } as const;

// How far through its level the profile is, from 0 to 100.
export function levelProgress(profile: Profile): number {
  if (profile.points_to_next === null) return 100;
  const floor = FLOORS[profile.level];
  const span = profile.points + profile.points_to_next - floor;
  return Math.round(((profile.points - floor) / span) * 100);
}

const halfUp = (total: number, count: number) => Math.floor(total / count + 0.5);

export type Pulse = {
  level: number | null;
  reporting: number;
  places: number;
  categories: { category: Category; level: number | null; reporting: number; places: number }[];
};

// How busy the campus is: the average level of the places that have one, and each category.
export function pulseOf(locations: LocationStatus[]): Pulse {
  const summary = (list: LocationStatus[]) => {
    const levels = list.flatMap((place) => (place.level === null ? [] : [place.level]));
    const total = levels.reduce((sum, level) => sum + level, 0);
    return {
      level: levels.length === 0 ? null : halfUp(total, levels.length),
      reporting: levels.length,
      places: list.length,
    };
  };
  const categories = CATEGORY_BUTTONS.flatMap(({ value }) => {
    if (value === "all") return [];
    const list = locations.filter((place) => place.category === value);
    return list.length === 0 ? [] : [{ category: value as Category, ...summary(list) }];
  });
  return { ...summary(locations), categories };
}

export type { CategoryChoice };

// The hour of the day in Istanbul (UTC+3, with no clock change).
export function istanbulHour(now: Date): number {
  return (now.getUTCHours() + 3) % 24;
}

// Letters of any case and accent compare equal: cafe finds café, sok finds Şok, istanbul finds İstanbul.
const fold = (text: string) =>
  text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/ı/g, "i");

// Whether the text is in the name, the building or the note of a place. Nothing typed matches all.
export function matchesQuery(place: Pick<LocationStatus, "name" | "building" | "note">, query: string): boolean {
  const needle = fold(query.trim());
  if (needle === "") return true;
  return fold([place.name, place.building ?? "", place.note ?? ""].join(" ")).includes(needle);
}

export type PlaceSort = "default" | "least_busy";

// Watched places first; then, when asked, the least busy first (no level last). The order is stable.
export function sortPlaces(list: LocationStatus[], sort: PlaceSort, watched: number[]): LocationStatus[] {
  const rank = (place: LocationStatus) => (sort === "least_busy" ? (place.level ?? 99) : 0);
  return [...list].sort(
    (a, b) => Number(watched.includes(b.id)) - Number(watched.includes(a.id)) || rank(a) - rank(b),
  );
}

// "just now", "5 min ago", "2 h ago", "1 d ago"; a time in the future or unreadable is just now.
export function timeAgo(iso: string, now: Date, t: Strings = STRINGS.en): string {
  const minutes = Math.floor((now.getTime() - new Date(iso).getTime()) / 60000);
  if (!Number.isFinite(minutes) || minutes < 1) return t.justNow;
  if (minutes < 60) return t.minAgo(minutes);
  return minutes < 1440 ? t.hoursAgo(Math.floor(minutes / 60)) : t.daysAgo(Math.floor(minutes / 1440));
}

// HH:MM in Istanbul (UTC+3).
export function istanbulClock(now: Date): string {
  const minutes = (now.getUTCHours() * 60 + now.getUTCMinutes() + 180) % 1440;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
}
