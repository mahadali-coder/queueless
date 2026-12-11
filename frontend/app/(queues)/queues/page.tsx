"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CategoryFilter } from "../../../components/queues/CategoryFilter";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { LocationCard } from "../../../components/queues/LocationCard";
import { fetchLeastBusy, type LeastBusyView } from "../../../components/queues/fetchLeastBusy";
import { fetchLocations } from "../../../components/queues/fetchLocations";
import { fetchNextShuttles } from "../../../components/queues/fetchNextShuttles";
import { fetchPattern, type PatternView } from "../../../components/queues/fetchPattern";
import { submitReport } from "../../../components/queues/submitReport";
import styles from "../../../components/queues/queues.module.css";
import { STRINGS } from "../../../components/queues/strings";
import {
  KEYS, becameQuiet, helperLevel, parseCount, parseLang, parseWatched,
} from "../../../components/queues/storage";
import type { CategoryChoice, LocationStatus, ShuttleNext } from "../../../components/queues/types";
import { useStored } from "../../../components/queues/useStored";

const REFRESH_MS = 30000;

export default function QueuesPage() {
  const [category, setCategory] = useState<CategoryChoice>("all");
  const [locations, setLocations] = useState<LocationStatus[] | null>(null);
  const [banner, setBanner] = useState<LeastBusyView>({ kind: "loading" });
  const [shuttles, setShuttles] = useState<ShuttleNext[]>([]);
  const [patterns, setPatterns] = useState<Record<number, PatternView>>({});
  const [notice, setNotice] = useState<string[]>([]);
  const [now, setNow] = useState(() => new Date());
  const [unreachable, setUnreachable] = useState(false);
  const [reportFailed, setReportFailed] = useState(false);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const pending = useRef<number | null>(null); // answers a second tap at once, before a render
  const latest = useRef(0); // only the answer of the newest refresh counts
  const chosen = useRef<CategoryChoice>("all");
  const shown = useRef<LocationStatus[] | null>(null); // the last list, to see who turned quiet

  const [langRaw, changeLang] = useStored(KEYS.lang);
  const [reportsRaw, changeReports] = useStored(KEYS.reports);
  const [watchedRaw, changeWatched] = useStored(KEYS.watched);
  const lang = parseLang(langRaw);
  const t = STRINGS[lang];
  const sent = parseCount(reportsRaw);
  const watched = useMemo(() => parseWatched(watchedRaw), [watchedRaw]);
  const watchedNow = useRef<number[]>([]);
  const textNow = useRef(t);
  useEffect(() => {
    watchedNow.current = watched;
    textNow.current = t;
  });

  const refresh = useCallback((choice: CategoryChoice) => {
    latest.current += 1;
    const ticket = latest.current;
    const wantsShuttles = choice === "all" || choice === "shuttle";
    void Promise.all([
      fetchLocations(choice),
      fetchLeastBusy(choice),
      wantsShuttles ? fetchNextShuttles() : Promise.resolve({ kind: "error" as const }),
    ]).then(([list, least, times]) => {
      if (ticket !== latest.current) return; // a newer refresh began, or the page is gone
      setUnreachable(list.kind === "error" || least.kind === "error");
      if (list.kind === "ok") {
        const quiet = becameQuiet(shown.current, list.locations, watchedNow.current);
        shown.current = list.locations;
        setNotice(quiet.map((place) => textNow.current.nowQuiet(place.name)));
        setLocations(list.locations);
      }
      setBanner(least);
      setShuttles(times.kind === "ok" ? times.items : []);
      setNow(new Date());
    });
  }, []);

  useEffect(() => {
    chosen.current = category;
    refresh(category);
    const timer = setInterval(() => refresh(category), REFRESH_MS);
    return () => {
      clearInterval(timer);
      latest.current += 1; // an answer still on its way is ignored
    };
  }, [category, refresh]);

  function choose(next: CategoryChoice) {
    if (next === category) return; // nothing changes, so no new answer would ever come
    shown.current = null;
    setLocations(null);
    setBanner({ kind: "loading" });
    setCategory(next);
  }

  async function report(id: number, level: number) {
    if (pending.current !== null) return;
    pending.current = id;
    setPendingId(id);
    setReportFailed(false);
    const result = await submitReport(id, level);
    pending.current = null;
    setPendingId(null);
    if (result.kind === "error") {
      setReportFailed(true);
      return;
    }
    changeReports((raw) => String(parseCount(raw) + 1));
    setLocations((list) => list?.map((place) => (place.id === id ? result.location : place)) ?? list);
    setNow(new Date());
    refresh(chosen.current);
  }

  function watch(id: number) {
    changeWatched((raw) => {
      const ids = parseWatched(raw);
      return JSON.stringify(ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]);
    });
  }

  function togglePattern(id: number) {
    if (patterns[id] !== undefined) {
      setPatterns((all) => Object.fromEntries(Object.entries(all).filter(([key]) => Number(key) !== id)));
      return;
    }
    setPatterns((all) => ({ ...all, [id]: { kind: "loading" } }));
    void fetchPattern(id).then((view) =>
      setPatterns((all) => (all[id] === undefined ? all : { ...all, [id]: view })),
    );
  }

  const ordered = locations && [...locations].sort(
    (a, b) => Number(watched.includes(b.id)) - Number(watched.includes(a.id)),
  );

  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <h1>QueueLess</h1>
        <button type="button" className={styles.lang} onClick={() => changeLang(() => (lang === "en" ? "tr" : "en"))}>
          {t.language}
        </button>
      </header>
      <p className={styles.tagline}>{t.tagline}</p>
      <p className={styles.helper} data-helper={helperLevel(sent)}>
        {t.helperLine(t.helper[helperLevel(sent)], sent)}
      </p>
      <CategoryFilter selected={category} onSelect={choose} t={t} />
      <LeastBusyBanner category={category} view={banner} t={t} />
      {notice.map((message) => (
        <p key={message} role="status" className={styles.notice}>
          {message}
        </p>
      ))}
      {unreachable && <p role="alert">{t.unreachable}</p>}
      {reportFailed && <p role="alert">{t.reportFailed}</p>}
      {ordered === null
        ? !unreachable && <p>{t.loading}</p>
        : ordered.map((place) => (
            <LocationCard
              key={place.id}
              location={place}
              now={now}
              busy={pendingId !== null}
              onReport={(level) => void report(place.id, level)}
              t={t}
              watched={watched.includes(place.id)}
              onWatch={() => watch(place.id)}
              shuttle={shuttles.find((item) => item.location_id === place.id) ?? null}
              pattern={patterns[place.id] ?? null}
              onPattern={() => togglePattern(place.id)}
            />
          ))}
    </main>
  );
}
