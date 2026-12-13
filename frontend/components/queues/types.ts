import type { components } from "../../lib/api/schema";

export type LocationStatus = components["schemas"]["LocationStatus"];
export type Category = LocationStatus["category"];
export type Kind = LocationStatus["kind"];
export type CategoryChoice = "all" | Category;

// The buttons of the filter, in order. `All` asks the backend for no category.
export const CATEGORY_BUTTONS: readonly { value: CategoryChoice; label: string }[] = [
  { value: "all", label: "All" },
  { value: "dining", label: "Dining" },
  { value: "markets", label: "Markets" },
  { value: "study", label: "Study" },
  { value: "sports", label: "Sports" },
  { value: "services", label: "Services" },
  { value: "shuttle", label: "Shuttle" },
];

export type Trend = NonNullable<LocationStatus["trend"]>;
export type Pattern = components["schemas"]["Pattern"];
export type ShuttleNext = components["schemas"]["NextShuttle"];

export type Profile = components["schemas"]["Profile"];
export type ReportResult = components["schemas"]["ReportResult"];
export type LeaderboardEntry = components["schemas"]["LeaderboardEntry"];
export type CategoryInsight = components["schemas"]["CategoryInsight"];
export type LevelName = Profile["level"];
export type BadgeId = Profile["badges"][number]["id"];
export type Reason = ReportResult["earned"]["reasons"][number];

export type AccountResult = components["schemas"]["AccountResult"];

export const BADGE_ICONS: Record<BadgeId, string> = {
  first_report: "🌱", scout: "🧭", early_bird: "🌅", lunch_rush: "🍽️", explorer: "🗺️",
  streak_3: "🔥", streak_7: "⚡", reports_50: "🏆",
};
export type HistoryItem = components["schemas"]["HistoryItem"];
