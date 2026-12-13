import { expect, test } from "vitest";
import { STRINGS } from "../../../components/queues/strings";
import { levelWords, patternSummary, reportSummary, statusWords } from "../../../components/queues/words";
import { becameQuiet, helperLevel, parseCount, parseLang, parseWatched } from "../../../components/queues/storage";
import { sample } from "./sample";

const now = new Date("2026-12-11T12:00:00Z");
const ago = (seconds: number) => new Date(now.getTime() - seconds * 1000).toISOString();
const hours = (change: Record<number, { average: number | null; report_count: number }>) =>
  Array.from({ length: 24 }, (_, hour) => ({ hour, average: null, report_count: 0, ...change[hour] }));

// spec: QUEUE-31
test("both languages have every text", () => {
  expect(Object.keys(STRINGS.tr).sort()).toEqual(Object.keys(STRINGS.en).sort());
  expect(Object.keys(STRINGS.tr.categories).sort()).toEqual(Object.keys(STRINGS.en.categories).sort());
});

// spec: QUEUE-31
test("the level words, the status and the summary come in Turkish", () => {
  expect(levelWords("queue", STRINGS.tr)).toEqual(["Sıra yok", "Kısa", "Uzun", "Çok uzun"]);
  expect(levelWords("crowd", STRINGS.tr)).toEqual(["Bol yer var", "Biraz yer var", "Kalabalık", "Dolu"]);
  expect(statusWords("crowd", 4, STRINGS.tr)).toBe("Dolu");
  expect(statusWords("queue", null, STRINGS.tr)).toBe("Yeni bildirim yok");
  expect(reportSummary(3, ago(240), now, STRINGS.tr)).toBe("3 bildirim, 4 dk önce");
  expect(reportSummary(1, ago(30), now, STRINGS.tr)).toBe("1 bildirim, şimdi");
});

// spec: QUEUE-29
test("the hour now is usually busy at 2.5 or more with 3 reports", () => {
  const found = patternSummary({ location_id: 1, now_hour: 12, hours: hours({ 12: { average: 2.5, report_count: 3 } }) });
  expect(found.usually).toBe("busy");
});

// spec: QUEUE-29
test("the hour now is usually quiet at 1.5 or less with 3 reports", () => {
  const found = patternSummary({ location_id: 1, now_hour: 12, hours: hours({ 12: { average: 1.5, report_count: 3 } }) });
  expect(found.usually).toBe("quiet");
});

// spec: QUEUE-29
test("with fewer than 3 reports in the hour, or an average between, it says nothing", () => {
  expect(patternSummary({ location_id: 1, now_hour: 12, hours: hours({ 12: { average: 4, report_count: 2 } }) }).usually).toBeNull();
  expect(patternSummary({ location_id: 1, now_hour: 12, hours: hours({ 12: { average: 2, report_count: 9 } }) }).usually).toBeNull();
});

// spec: QUEUE-29
test("the best hour is the lowest average among hours with 3 reports, the earliest on a tie", () => {
  const found = patternSummary({
    location_id: 1,
    now_hour: 12,
    hours: hours({
      9: { average: 1, report_count: 2 }, // too few reports
      14: { average: 1.4, report_count: 3 },
      16: { average: 1.4, report_count: 8 },
      18: { average: 3, report_count: 5 },
    }),
  });
  expect(found.best).toBe(14);
  expect(patternSummary({ location_id: 1, now_hour: 12, hours: hours({}) }).best).toBeNull();
});

// spec: QUEUE-32
test.each([[0, "newcomer"], [4, "newcomer"], [5, "helper"], [19, "helper"], [20, "hero"], [300, "hero"]] as const)(
  "%i reports is %s",
  (count, level) => expect(helperLevel(count)).toBe(level),
);

// spec: QUEUE-31, QUEUE-32, QUEUE-33
test("what the browser kept is read with care", () => {
  expect(parseLang("tr")).toBe("tr");
  expect([parseLang(null), parseLang("de"), parseLang("")]).toEqual(["en", "en", "en"]);
  expect([parseCount("7"), parseCount("-3"), parseCount("x"), parseCount(null), parseCount("2.5")]).toEqual([7, 0, 0, 0, 0]);
  expect(parseWatched("[3,1]")).toEqual([3, 1]);
  expect([parseWatched(null), parseWatched("x"), parseWatched('{"a":1}')]).toEqual([[], [], []]);
  expect(parseWatched('[1,"a",2.5,-1,2]')).toEqual([1, 2]);
});

// spec: QUEUE-33
test("a watched place that turns quiet is named, once", () => {
  const was = [sample({ id: 1, level: 4 }), sample({ id: 2, level: 3 }), sample({ id: 3, level: null })];
  const now2 = [sample({ id: 1, level: 1 }), sample({ id: 2, level: 3 }), sample({ id: 3, level: 2 })];
  expect(becameQuiet(was, now2, [1, 3]).map((p) => p.id)).toEqual([1, 3]); // from higher, and from none
  expect(becameQuiet(was, now2, [2])).toEqual([]); // still busy
  expect(becameQuiet(now2, now2, [1, 3])).toEqual([]); // it was quiet already
  expect(becameQuiet(null, now2, [1])).toEqual([]); // the first answer is not a change
  expect(becameQuiet(was, now2, [])).toEqual([]); // nothing watched
});
