"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CategoryFilter } from "../../../components/queues/CategoryFilter";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { LocationCard } from "../../../components/queues/LocationCard";
import { PlaceTools } from "../../../components/queues/PlaceTools";
import { Pulse } from "../../../components/queues/Pulse";
import { ReportMessages } from "../../../components/queues/ReportMessages";
import { Shell, useQueues } from "../../../components/queues/Shell";
import { fetchLeastBusy, type LeastBusyView } from "../../../components/queues/fetchLeastBusy";
import { fetchLocations } from "../../../components/queues/fetchLocations";
import { fetchNextShuttles } from "../../../components/queues/fetchNextShuttles";
import { fetchPattern, type PatternView } from "../../../components/queues/fetchPattern";
import styles from "../../../components/queues/queues.module.css";
import { becameQuiet } from "../../../components/queues/storage";
import { placeUrl, sharePlace } from "../../../components/queues/share";
import type { CategoryChoice, LocationStatus, ShuttleNext } from "../../../components/queues/types";
import { useReport } from "../../../components/queues/useReport";
import { useWatched } from "../../../components/queues/useWatched";
import { istanbulClock, matchesQuery, sortPlaces, statusWords, type PlaceSort } from "../../../components/queues/words";

const REFRESH_MS = 30000;
const COPIED_MS = 2000;

function Places() {
  const { t, me } = useQueues();
  const [category, setCategory] = useState<CategoryChoice>("all");
  const [locations, setLocations] = useState<LocationStatus[] | null>(null);
  const [banner, setBanner] = useState<LeastBusyView>({ kind: "loading" });
  const [shuttles, setShuttles] = useState<ShuttleNext[]>([]);
  const [patterns, setPatterns] = useState<Record<number, PatternView>>({});
  const [notice, setNotice] = useState<string[]>([]);
  const [now, setNow] = useState(() => new Date());
  const [unreachable, setUnreachable] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<PlaceSort>("default");
  const [minutes, setMinutes] = useState<Record<number, number>>({}); // the wait chosen on each card
  const latest = useRef(0); // only the answer of the newest refresh counts
  const chosen = useRef<CategoryChoice>("all");
  const shown = useRef<LocationStatus[] | null>(null); // the last list, to see who turned quiet

  const { watched, toggle: watch } = useWatched();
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

  const { pendingId, report, notes } = useReport((done) => {
    setMinutes((all) => Object.fromEntries(Object.entries(all).filter(([key]) => Number(key) !== done.location.id)));
    setLocations((list) => list?.map((place) => (place.id === done.location.id ? done.location : place)) ?? list);
    setNow(new Date());
    refresh(chosen.current);
  });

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

  async function share(place: LocationStatus) {
    const text = t.shareText(place.name, statusWords(place.kind, place.level, t));
    if ((await sharePlace(text, placeUrl(place.id))) === "copied") {
      setCopiedId(place.id);
      setTimeout(() => setCopiedId(null), COPIED_MS);
    }
  }

  const shownPlaces = useMemo(
    () => (locations === null ? null : sortPlaces(locations.filter((place) => matchesQuery(place, query)), sort, watched)),
    [locations, query, sort, watched],
  );

  return (
    <>
      <p className={styles.tagline}>{t.tagline}</p>
      <CategoryFilter selected={category} onSelect={choose} t={t} />
      <LeastBusyBanner category={category} view={banner} t={t} />
      {locations !== null && <Pulse locations={locations} t={t} />}
      {notice.map((message) => (
        <p key={message} role="status" className={styles.notice}>
          {message}
        </p>
      ))}
      <ReportMessages notes={notes} me={me} t={t} />
      {unreachable && <p role="alert">{t.unreachable}</p>}
      <PlaceTools query={query} onQuery={setQuery} sort={sort} onSort={setSort} t={t} />
      <p className={styles.updated}>
        <span>{t.updatedAt(istanbulClock(now))}</span>
        <button type="button" className={styles.link} onClick={() => refresh(category)}>
          {t.refresh}
        </button>
      </p>
      {shownPlaces === null
        ? !unreachable && <p>{t.loading}</p>
        : shownPlaces.length === 0
          ? <p>{t.noMatch}</p>
          : shownPlaces.map((place) => (
              <LocationCard
                key={place.id}
                location={place}
                now={now}
                busy={pendingId !== null}
                onReport={(level) => void report(place.id, level, minutes[place.id] ?? null)}
                minutes={minutes[place.id] ?? null}
                onMinutes={(choice) =>
                  setMinutes((all) =>
                    choice === null
                      ? Object.fromEntries(Object.entries(all).filter(([key]) => Number(key) !== place.id))
                      : { ...all, [place.id]: choice },
                  )
                }
                t={t}
                watched={watched.includes(place.id)}
                onWatch={() => watch(place.id)}
                shuttle={shuttles.find((item) => item.location_id === place.id) ?? null}
                pattern={patterns[place.id] ?? null}
                onPattern={() => togglePattern(place.id)}
                onShare={() => void share(place)}
                copied={copiedId === place.id}
              />
            ))}
    </>
  );
}

export default function QueuesPage() {
  return (
    <Shell active="places">
      <Places />
    </Shell>
  );
}
