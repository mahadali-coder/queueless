import { expect, test } from "vitest";
import { STRINGS } from "../../../components/queues/strings";
import { istanbulClock, istanbulHour, levelProgress, matchesQuery, pulseOf, sortPlaces, timeAgo, tipFor } from "../../../components/queues/words";
import { profile } from "./stub";
import { sample } from "./sample";

// spec: QUEUE-57
test.each([
  [1, "busier", "go_now"], [2, "busier", "go_now"], [1, "steady", null], [2, "quieter", null],
  [3, "quieter", "wait"], [4, "quieter", "wait"], [3, "steady", "other"], [4, "busier", "other"],
  [3, null, "other"], [null, "busier", null], [null, null, null],
] as const)("level %s and trend %s give the tip %s", (level, trend, tip) => {
  expect(tipFor(sample({ level, trend }))).toBe(tip);
});

// spec: QUEUE-57
test("the tips come in both languages", () => {
  expect(STRINGS.en.tips.go_now).toBe("Go now: it is getting busier");
  expect(STRINGS.en.tips.wait).toBe("Worth waiting: it is getting quieter");
  expect(STRINGS.en.tips.other).toBe("Busy: try a quieter place");
  expect(Object.keys(STRINGS.tr.tips).sort()).toEqual(["go_now", "other", "wait"]);
});

// spec: QUEUE-54
test.each([
  ["newcomer", 0, 50, 0], ["newcomer", 25, 25, 50], ["helper", 55, 95, 5], ["hero", 700, 300, 50],
] as const)("the %s with %i points and %i to go is %i%% of the way", (level, points, toNext, percent) => {
  expect(levelProgress(profile({ level, points, points_to_next: toNext }))).toBe(percent);
});

// spec: QUEUE-54
test("the top level is full", () => {
  expect(levelProgress(profile({ level: "legend", points: 3000, next_level: null, points_to_next: null }))).toBe(100);
});

// spec: QUEUE-48
test("the pulse averages the places that have a level, and counts each category", () => {
  const found = pulseOf([
    sample({ id: 1, category: "dining", level: 3 }),
    sample({ id: 2, category: "dining", level: 2 }),
    sample({ id: 3, category: "study", kind: "crowd", level: 4 }),
    sample({ id: 4, category: "sports", kind: "crowd" }),
  ]);
  expect(found.level).toBe(3); // 9 / 3 = 3
  expect([found.reporting, found.places]).toEqual([3, 4]);
  expect(found.categories).toEqual([
    { category: "dining", level: 3, reporting: 2, places: 2 }, // 2.5 rounds up
    { category: "study", level: 4, reporting: 1, places: 1 },
    { category: "sports", level: null, reporting: 0, places: 1 },
  ]);
});

// spec: QUEUE-48
test("with no level anywhere the pulse has none", () => {
  const found = pulseOf([sample({ id: 1 })]);
  expect(found.level).toBeNull();
  expect(pulseOf([]).level).toBeNull();
});

// spec: QUEUE-29
test("the hour in Istanbul is 3 hours ahead of UTC", () => {
  expect(istanbulHour(new Date("2026-12-11T12:00:00Z"))).toBe(15);
  expect(istanbulHour(new Date("2026-12-11T22:30:00Z"))).toBe(1);
});


// spec: QUEUE-65
test.each([
  ["cafe", "Student Center café", true], ["CAFE", "Student Center café", true],
  ["sok", "Şok Market", true], ["şok", "Şok Market", true], ["istanbul", "İstanbul", true],
  ["dorm 6", "Dorm 6 mini market", true], ["pizza", "Dorm 4-5 food outlets", false], ["", "Anything", true],
  ["  library ", "Library", true],
])("the search %j finds %j: %s", (query, name, found) => {
  expect(matchesQuery(sample({ name, building: null, note: null }), query)).toBe(found);
});

// spec: QUEUE-65
test("the search looks in the building and the note too", () => {
  const place = sample({ name: "Main dining hall", building: "Student Center, floor -3", note: "Pizza Hot Slice, Kumpir House" });
  expect(matchesQuery(place, "floor -3")).toBe(true);
  expect(matchesQuery(place, "kumpir")).toBe(true);
  expect(matchesQuery(place, "sushi")).toBe(false);
});

const trio = [sample({ id: 1, level: 3 }), sample({ id: 2, level: null }), sample({ id: 3, level: 1 }), sample({ id: 4, level: 3 })];

// spec: QUEUE-65
test("the default order is kept, and least busy first puts places without a level last", () => {
  expect(sortPlaces(trio, "default", []).map((p) => p.id)).toEqual([1, 2, 3, 4]);
  expect(sortPlaces(trio, "least_busy", []).map((p) => p.id)).toEqual([3, 1, 4, 2]);
});

// spec: QUEUE-65
test("watched places stay first in both orders, and the list is not changed", () => {
  const before = trio.map((p) => p.id);
  expect(sortPlaces(trio, "least_busy", [4]).map((p) => p.id)).toEqual([4, 3, 1, 2]);
  expect(sortPlaces(trio, "default", [3, 2]).map((p) => p.id)).toEqual([2, 3, 1, 4]);
  expect(trio.map((p) => p.id)).toEqual(before);
});

const at = new Date("2026-12-11T12:00:00Z");
const back = (seconds: number) => new Date(at.getTime() - seconds * 1000).toISOString();

// spec: QUEUE-68
test.each([[10, "just now"], [90, "1 min ago"], [3540, "59 min ago"], [3600, "1 h ago"], [7300, "2 h ago"], [86400, "1 d ago"], [-30, "just now"]])(
  "%i seconds ago reads %s",
  (seconds, words) => expect(timeAgo(back(seconds), at, STRINGS.en)).toBe(words),
);

// spec: QUEUE-68
test("a time that cannot be read is just now, and the words come in Turkish", () => {
  expect(timeAgo("not a time", at, STRINGS.en)).toBe("just now");
  expect(timeAgo(back(7300), at, STRINGS.tr)).toBe("2 sa önce");
});

// spec: QUEUE-69
test("the clock of the last answer is Istanbul time", () => {
  expect(istanbulClock(new Date("2026-12-11T12:05:00Z"))).toBe("15:05");
  expect(istanbulClock(new Date("2026-12-11T22:30:00Z"))).toBe("01:30");
});

// spec: QUEUE-68
test("the earned line names the daily goal", () => {
  expect(STRINGS.en.earnedLine(30, ["report", "scout", "daily_goal"])).toBe("+30 points: report, scout bonus, daily goal");
  expect(STRINGS.tr.earnedLine(30, ["report", "daily_goal"])).toBe("+30 puan: bildirim, günlük hedef");
});
