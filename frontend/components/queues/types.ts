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
