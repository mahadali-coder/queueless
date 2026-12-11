import { expect, test } from "vitest";
import { levelWords, reportSummary, statusWords } from "../../../components/queues/words";

const now = new Date("2026-12-11T12:00:00Z");
const ago = (seconds: number) => new Date(now.getTime() - seconds * 1000).toISOString();

// spec: QUEUE-13
test("the words of the two kinds", () => {
  expect(levelWords("queue")).toEqual(["No line", "Short", "Long", "Very long"]);
  expect(levelWords("crowd")).toEqual(["Plenty of space", "Some space", "Busy", "Full"]);
});

// spec: QUEUE-13
test("a level gives the words of its kind", () => {
  expect(statusWords("queue", 3)).toBe("Long");
  expect(statusWords("crowd", 3)).toBe("Busy");
  expect(statusWords("crowd", 4)).toBe("Full");
});

// spec: QUEUE-13
test.each([null, 0, 5, 2.5, -1, Number.NaN])("level %s gives no recent reports", (level) => {
  expect(statusWords("queue", level)).toBe("No recent reports");
});

// spec: QUEUE-13
test("the summary counts the reports and says how long ago the last one came", () => {
  expect(reportSummary(3, ago(240), now)).toBe("3 reports, 4 min ago");
  expect(reportSummary(1, ago(30), now)).toBe("1 report, just now");
});

// spec: QUEUE-13
test("a time in the future, or one that cannot be read, is just now", () => {
  expect(reportSummary(2, ago(-5), now)).toBe("2 reports, just now");
  expect(reportSummary(2, "not a time", now)).toBe("2 reports, just now");
});

// spec: QUEUE-13
test("no reports gives no summary", () => {
  expect(reportSummary(0, null, now)).toBe("");
});
