import { expect, test, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { LocationCard } from "../../../components/queues/LocationCard";
import { PatternChart } from "../../../components/queues/PatternChart";
import { fetchNextShuttles } from "../../../components/queues/fetchNextShuttles";
import { fetchPattern } from "../../../components/queues/fetchPattern";
import { STRINGS } from "../../../components/queues/strings";
import { sample } from "./sample";

const now = new Date("2026-12-11T12:00:00Z");
const plain = { now, busy: false, onReport: () => {} };
const pattern = (change: Record<number, { average: number | null; report_count: number }> = {}, nowHour = 12) => ({
  location_id: 1,
  now_hour: nowHour,
  hours: Array.from({ length: 24 }, (_, hour) => ({ hour, average: null, report_count: 0, ...change[hour] })),
});
const answer = (body: unknown, status = 200) => async () => new Response(JSON.stringify(body), { status });

// spec: QUEUE-26
test("the bar has 4 segments, filled up to the level, and is a meter named for the place", () => {
  render(<LocationCard location={sample({ level: 3, report_count: 1, last_report_at: now.toISOString() })} {...plain} />);
  const meter = screen.getByRole("meter", { name: "Busyness of Main dining hall" });
  expect(meter).toHaveAttribute("aria-valuenow", "3");
  expect(meter).toHaveAttribute("aria-valuemin", "1");
  expect(meter).toHaveAttribute("aria-valuemax", "4");
  expect(meter.querySelectorAll("[data-segment]")).toHaveLength(4);
  expect(meter.querySelectorAll("[data-filled='true']")).toHaveLength(3);
});

// spec: QUEUE-26
test("with no level the bar is empty", () => {
  render(<LocationCard location={sample()} {...plain} />);
  const meter = screen.getByRole("meter");
  expect(meter).not.toHaveAttribute("aria-valuenow");
  expect(meter.querySelectorAll("[data-filled='true']")).toHaveLength(0);
});

// spec: QUEUE-26
test("the colour follows the level", () => {
  const { container, rerender } = render(<LocationCard location={sample({ level: 1 })} {...plain} />);
  const first = container.querySelector("article")?.getAttribute("data-level");
  rerender(<LocationCard location={sample({ level: 4 })} {...plain} />);
  expect(first).toBe("1");
  expect(container.querySelector("article")).toHaveAttribute("data-level", "4");
});

// spec: QUEUE-28
test.each([["busier", "Getting busier"], ["quieter", "Getting quieter"], ["steady", "Steady"]] as const)(
  "a %s trend says %s",
  (trend, words) => {
    render(<LocationCard location={sample({ level: 2, trend })} {...plain} />);
    expect(screen.getByText(words)).toBeInTheDocument();
  },
);

// spec: QUEUE-28
test("with no trend, nothing is said", () => {
  render(<LocationCard location={sample({ level: 2, trend: null })} {...plain} />);
  expect(screen.queryByText(/Getting|Steady/)).toBeNull();
});

// spec: QUEUE-30
test("a shuttle card shows the next departure, or says there is no time", () => {
  const stop = sample({ category: "shuttle", name: "Shuttle to Kadıköy" });
  const { unmount } = render(<LocationCard location={stop} {...plain} shuttle={{ location_id: 1, next: "11:40", minutes: 5 }} />);
  expect(screen.getByText("Next shuttle 11:40 (in 5 min)")).toBeInTheDocument();
  unmount();
  render(<LocationCard location={stop} {...plain} shuttle={{ location_id: 1, next: null, minutes: null }} />);
  expect(screen.getByText("No shuttle time available")).toBeInTheDocument();
});

// spec: QUEUE-30
test("with no answer, or on a place that is no shuttle, nothing is shown", () => {
  const { unmount } = render(<LocationCard location={sample({ category: "shuttle" })} {...plain} shuttle={null} />);
  expect(screen.queryByText(/shuttle time|Next shuttle/)).toBeNull();
  unmount();
  render(<LocationCard location={sample()} {...plain} shuttle={{ location_id: 1, next: "11:40", minutes: 5 }} />);
  expect(screen.queryByText(/Next shuttle/)).toBeNull();
});

// spec: QUEUE-33
test("the star watches and stops watching", () => {
  const onWatch = vi.fn();
  const { rerender } = render(<LocationCard location={sample()} {...plain} watched={false} onWatch={onWatch} />);
  fireEvent.click(screen.getByRole("button", { name: "Watch: Main dining hall" }));
  expect(onWatch).toHaveBeenCalledTimes(1);
  rerender(<LocationCard location={sample()} {...plain} watched onWatch={onWatch} />);
  expect(screen.getByRole("button", { name: "Stop watching: Main dining hall" })).toHaveAttribute("aria-pressed", "true");
});

// spec: QUEUE-29
test("the typical day button asks, and shows what came", () => {
  const onPattern = vi.fn();
  const { rerender } = render(<LocationCard location={sample()} {...plain} onPattern={onPattern} />);
  fireEvent.click(screen.getByRole("button", { name: "Typical day" }));
  expect(onPattern).toHaveBeenCalledTimes(1);
  rerender(<LocationCard location={sample()} {...plain} pattern={{ kind: "loading" }} />);
  expect(screen.getByText("Loading…")).toBeInTheDocument();
  rerender(<LocationCard location={sample()} {...plain} pattern={{ kind: "error" }} />);
  expect(screen.getByText("Could not load the typical day.")).toBeInTheDocument();
  rerender(<LocationCard location={sample()} {...plain} pattern={{ kind: "ok", pattern: pattern() }} />);
  expect(screen.getAllByTestId("bar")).toHaveLength(24);
  expect(screen.getByRole("button", { name: "Hide typical day" })).toBeInTheDocument();
});

// spec: QUEUE-31
test("a card can be shown in Turkish", () => {
  render(<LocationCard location={sample({ level: 3, kind: "queue" })} {...plain} t={STRINGS.tr} />);
  expect(screen.getByTestId("status")).toHaveTextContent("Uzun");
  expect(screen.getAllByRole("button").some((b) => b.textContent === "Sıra yok")).toBe(true);
});

// spec: QUEUE-29
test("the chart has 24 bars, marks the current hour and says when it is usually busy", () => {
  render(<PatternChart pattern={pattern({ 12: { average: 3.2, report_count: 6 }, 15: { average: 1.2, report_count: 4 } })} t={STRINGS.en} />);
  const bars = screen.getAllByTestId("bar");
  expect(bars).toHaveLength(24);
  expect(bars.filter((bar) => bar.getAttribute("aria-current") === "true").map((bar) => bar.getAttribute("data-hour"))).toEqual(["12"]);
  expect(screen.getByText("Usually busy now")).toBeInTheDocument();
  expect(screen.getByText("Best time: 15:00")).toBeInTheDocument();
});

// spec: QUEUE-29
test("the chart says when it is usually quiet, and says nothing when it cannot tell", () => {
  const { unmount } = render(<PatternChart pattern={pattern({ 12: { average: 1.2, report_count: 5 } })} t={STRINGS.en} />);
  expect(screen.getByText("Usually quiet now")).toBeInTheDocument();
  unmount();
  render(<PatternChart pattern={pattern()} t={STRINGS.en} />);
  expect(screen.queryByText(/Usually|Best time/)).toBeNull();
});

// spec: QUEUE-27
test("the banner is a card with the name, building, status, bar and trend", () => {
  const found = sample({ name: "Dorm 6 mini market", building: "Dorm 6", level: 1, trend: "quieter" });
  render(<LeastBusyBanner category="all" view={{ kind: "ok", location: found }} />);
  expect(screen.getByText("Least busy now")).toBeInTheDocument();
  expect(screen.getByText("Dorm 6 mini market")).toBeInTheDocument();
  expect(screen.getByText("Dorm 6")).toBeInTheDocument();
  expect(screen.getByText("No line")).toBeInTheDocument();
  expect(screen.getByText("Getting quieter")).toBeInTheDocument();
  expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "1");
  expect(screen.getByRole("region", { name: "Least busy now" })).toHaveAttribute("data-level", "1");
});

// spec: QUEUE-31
test("the banner can be shown in Turkish", () => {
  render(<LeastBusyBanner category="dining" t={STRINGS.tr} view={{ kind: "ok", location: null }} />);
  expect(screen.getByText("Şu an en az kalabalık")).toBeInTheDocument();
  expect(screen.getByText("Yemek")).toBeInTheDocument();
  expect(screen.getByText("Henüz yeni bildirim yok. İlk bildiren sen ol.")).toBeInTheDocument();
});

// spec: QUEUE-29
test("the pattern call asks for the place and gives the answer, or an error", async () => {
  const seen: string[] = [];
  const spy = async (url: string) => {
    seen.push(url);
    return new Response(JSON.stringify(pattern()));
  };
  expect(await fetchPattern(3, spy)).toEqual({ kind: "ok", pattern: pattern() });
  expect(seen).toEqual(["/api/queues/locations/3/pattern"]);
  expect(await fetchPattern(3, answer({}, 404))).toEqual({ kind: "error" });
  expect(await fetchPattern(3, answer({ nope: 1 }))).toEqual({ kind: "error" });
  expect(await fetchPattern(3, async () => { throw new TypeError("refused"); })).toEqual({ kind: "error" });
});

// spec: QUEUE-30
test("the shuttle call asks for the next departures and gives them, or an error", async () => {
  const items = [{ location_id: 16, next: "11:40", minutes: 5 }, { location_id: 17, next: null, minutes: null }];
  const seen: string[] = [];
  const spy = async (url: string) => {
    seen.push(url);
    return new Response(JSON.stringify(items));
  };
  expect(await fetchNextShuttles(spy)).toEqual({ kind: "ok", items });
  expect(seen).toEqual(["/api/queues/next-shuttles"]);
  expect(await fetchNextShuttles(answer({}, 500))).toEqual({ kind: "error" });
  expect(await fetchNextShuttles(answer({ nope: 1 }))).toEqual({ kind: "error" });
});


// spec: QUEUE-74
test.each([["low", "Low confidence"], ["mixed", "Mixed reports"]] as const)("a %s confidence says %s", (confidence, words) => {
  render(<LocationCard location={sample({ level: 2, confidence })} {...plain} />);
  expect(screen.getByText(words)).toBeInTheDocument();
});

// spec: QUEUE-74
test.each(["good", "none"] as const)("a %s confidence says nothing", (confidence) => {
  render(<LocationCard location={sample({ level: 2, confidence })} {...plain} />);
  expect(screen.queryByText(/confidence|Mixed reports/i)).toBeNull();
});

// spec: QUEUE-76
test("a card with a wait says about how long", () => {
  render(<LocationCard location={sample({ level: 3, wait_minutes: 12 })} {...plain} />);
  expect(screen.getByText("About 12 min wait")).toBeInTheDocument();
});

// spec: QUEUE-76
test("a card without a wait says nothing about it", () => {
  render(<LocationCard location={sample({ level: 3 })} {...plain} />);
  expect(screen.queryByText(/min wait/)).toBeNull();
});

// spec: QUEUE-76
test("a queue card offers 5, 10, 15, 20 and 30 minutes, and a choice can be taken back", () => {
  const onMinutes = vi.fn();
  const { rerender } = render(<LocationCard location={sample()} {...plain} minutes={null} onMinutes={onMinutes} />);
  const group = within(screen.getByRole("group", { name: "Wait (optional)" }));
  expect(group.getAllByRole("button").map((b) => b.textContent)).toEqual(["5 min", "10 min", "15 min", "20 min", "30 min"]);
  fireEvent.click(group.getByRole("button", { name: "15 min" }));
  expect(onMinutes).toHaveBeenLastCalledWith(15);
  rerender(<LocationCard location={sample()} {...plain} minutes={15} onMinutes={onMinutes} />);
  expect(screen.getByRole("button", { name: "15 min" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByRole("button", { name: "15 min" }));
  expect(onMinutes).toHaveBeenLastCalledWith(null);
});

// spec: QUEUE-76
test("a crowd card (the library, the sports) offers no wait", () => {
  render(<LocationCard location={sample({ kind: "crowd", category: "study" })} {...plain} />);
  expect(screen.queryByRole("group", { name: "Wait (optional)" })).toBeNull();
});

// spec: QUEUE-31
test("the new words come in Turkish", () => {
  render(<LocationCard location={sample({ level: 3, confidence: "mixed", wait_minutes: 7 })} {...plain} t={STRINGS.tr} />);
  expect(screen.getByText("Bildirimler karışık")).toBeInTheDocument();
  expect(screen.getByText("Yaklaşık 7 dk bekleme")).toBeInTheDocument();
  expect(screen.getByRole("group", { name: "Bekleme (isteğe bağlı)" })).toBeInTheDocument();
});
