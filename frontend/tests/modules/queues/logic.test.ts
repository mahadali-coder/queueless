import { expect, test } from "vitest";
import { STRINGS } from "../../../components/queues/strings";
import { istanbulHour, levelProgress, pulseOf, tipFor } from "../../../components/queues/words";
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
