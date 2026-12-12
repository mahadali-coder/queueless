"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CategoryFilter } from "../../../components/queues/CategoryFilter";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { LocationCard } from "../../../components/queues/LocationCard";
import { Pulse } from "../../../components/queues/Pulse";
import { Shell, useQueues } from "../../../components/queues/Shell";
import { fetchLeastBusy, type LeastBusyView } from "../../../components/queues/fetchLeastBusy";
import { fetchLocations } from "../../../components/queues/fetchLocations";
import { fetchNextShuttles } from "../../../components/queues/fetchNextShuttles";
import { fetchPattern, type PatternView } from "../../../components/queues/fetchPattern";
import styles from "../../../components/queues/queues.module.css";
import { KEYS, becameQuiet, parseWatched } from "../../../components/queues/storage";
import { submitReport } from "../../../components/queues/submitReport";
import type { CategoryChoice, LocationStatus, ShuttleNext } from "../../../components/queues/types";
import { useStored } from "../../../components/queues/useStored";
import { statusWords } from "../../../components/queues/words";

const REFRESH_MS = 30000;
const COPIED_MS = 2000;

function Places() {
  const { t, me, setMe } = useQueues();
  const [category, setCategory] = useState<CategoryChoice>("all");
  const [locations, setLocations] = useState<LocationStatus[] | null>(null);
  const [banner, setBanner] = useState<LeastBusyView>({ kind: "loading" });
  const [shuttles, setShuttles] = useState<ShuttleNext[]>([]);
  const [patterns, setPatterns] = useState<Record<number, PatternView>>({});
  const [notice, setNotice] = useState<string[]>([]);
  const [now, setNow] = useState(() => new Date());
  const [unreachable, setUnreachable] = useState(false);
  const [reportFailed, setReportFailed] = useState(false);
  const [signInPrompt, setSignInPrompt] = useState(false);
  const [wait, setWait] = useState<number | null>(null);
  const [earned, setEarned] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const pending = useRef<number | null>(null); // answers a second tap at once, before a render
  const latest = useRef(0); // only the answer of the newest refresh counts
  const chosen = useRef<CategoryChoice>("all");
  const shown = useRef<LocationStatus[] | null>(null); // the last list, to see who turned quiet

  const [watchedRaw, changeWatched] = useStored(KEYS.watched);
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
    if (me.kind === "loading") return;
    if (me.kind === "out") {
      setSignInPrompt(true);
      return;
    }
    if (pending.current !== null) return;
    pending.current = id;
    setPendingId(id);
    setReportFailed(false);
    setWait(null);
    setEarned(null);
    setSignInPrompt(false);
    const outcome = await submitReport(id, level);
    pending.current = null;
    setPendingId(null);
    if (outcome.kind === "signin") {
      setMe({ kind: "out" });
      setSignInPrompt(true);
    } else if (outcome.kind === "wait") {
      setWait(outcome.seconds);
    } else if (outcome.kind === "error") {
      setReportFailed(true);
    } else {
      const done = outcome.result;
      setMe({ kind: "in", profile: done.profile });
      setEarned(t.earnedLine(done.earned.points, done.earned.reasons));
      setLocations((list) => list?.map((place) => (place.id === id ? done.location : place)) ?? list);
      setNow(new Date());
      refresh(chosen.current);
    }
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

  async function share(place: LocationStatus) {
    const text = t.shareText(place.name, statusWords(place.kind, place.level, t));
    const url = `${globalThis.location.origin}/queues`;
    try {
      if (typeof navigator.share === "function") {
        await navigator.share({ title: "QueueLess", text, url });
        return;
      }
      await navigator.clipboard.writeText(`${text} ${url}`);
      setCopiedId(place.id);
      setTimeout(() => setCopiedId(null), COPIED_MS);
    } catch {
      // the person closed the share sheet, or the device allows neither: nothing to say
    }
  }

  const ordered = locations && [...locations].sort(
    (a, b) => Number(watched.includes(b.id)) - Number(watched.includes(a.id)),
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
      {earned !== null && (
        <p role="status" className={styles.toast}>
          {earned}
        </p>
      )}
      {signInPrompt && me.kind !== "in" && (
        <p role="status" className={styles.prompt}>
          <span>{t.signInToReport}</span> <Link href="/queues/login">{t.signIn}</Link>{" "}
          <Link href="/queues/signup">{t.signUp}</Link>
        </p>
      )}
      {unreachable && <p role="alert">{t.unreachable}</p>}
      {reportFailed && <p role="alert">{t.reportFailed}</p>}
      {wait !== null && <p role="alert">{t.waitToReport(wait)}</p>}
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
