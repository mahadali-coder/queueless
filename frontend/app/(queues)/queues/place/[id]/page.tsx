"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { LocationCard } from "../../../../../components/queues/LocationCard";
import { ReportMessages } from "../../../../../components/queues/ReportMessages";
import { Shell, useQueues } from "../../../../../components/queues/Shell";
import { fetchLocations } from "../../../../../components/queues/fetchLocations";
import { fetchNextShuttles } from "../../../../../components/queues/fetchNextShuttles";
import { fetchPattern, type PatternView } from "../../../../../components/queues/fetchPattern";
import styles from "../../../../../components/queues/queues.module.css";
import { placeUrl, sharePlace } from "../../../../../components/queues/share";
import type { LocationStatus, ShuttleNext } from "../../../../../components/queues/types";
import { useReport } from "../../../../../components/queues/useReport";
import { useWatched } from "../../../../../components/queues/useWatched";
import { statusWords } from "../../../../../components/queues/words";

const REFRESH_MS = 30000;
const COPIED_MS = 2000;
type View = { kind: "loading" } | { kind: "ok"; place: LocationStatus } | { kind: "missing" } | { kind: "error" };

function PlaceView() {
  const { t, me } = useQueues();
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const valid = Number.isInteger(id) && id > 0;
  const [view, setView] = useState<View>(valid ? { kind: "loading" } : { kind: "missing" });
  const [shuttle, setShuttle] = useState<ShuttleNext | null>(null);
  const [pattern, setPattern] = useState<PatternView>({ kind: "loading" });
  const [showPattern, setShowPattern] = useState(true);
  const [now, setNow] = useState(() => new Date());
  const [copied, setCopied] = useState(false);
  const [minutes, setMinutes] = useState<number | null>(null); // the wait chosen for the next report
  const { watched, toggle: watch } = useWatched();

  const load = useCallback(() => {
    if (!valid) return;
    void Promise.all([fetchLocations("all"), fetchNextShuttles(), fetchPattern(id)]).then(([list, times, shape]) => {
      if (list.kind === "error") {
        setView({ kind: "error" });
      } else {
        const place = list.locations.find((candidate) => candidate.id === id);
        setView(place ? { kind: "ok", place } : { kind: "missing" });
      }
      setShuttle(times.kind === "ok" ? (times.items.find((item) => item.location_id === id) ?? null) : null);
      setPattern(shape);
      setNow(new Date());
    });
  }, [id, valid]);

  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const { pendingId, report, notes } = useReport((done) => {
    setView({ kind: "ok", place: done.location });
    setMinutes(null);
    setNow(new Date());
    load();
  });

  async function share(place: LocationStatus) {
    const text = t.shareText(place.name, statusWords(place.kind, place.level, t));
    if ((await sharePlace(text, placeUrl(place.id))) === "copied") {
      setCopied(true);
      setTimeout(() => setCopied(false), COPIED_MS);
    }
  }

  return (
    <>
      <p>
        <Link href="/queues">{t.backToPlaces}</Link>
      </p>
      <ReportMessages notes={notes} me={me} t={t} />
      {view.kind === "loading" && <p>{t.loading}</p>}
      {view.kind === "error" && <p role="alert">{t.unreachable}</p>}
      {view.kind === "missing" && <p className={styles.tagline}>{t.placeNotFound}</p>}
      {view.kind === "ok" && (
        <LocationCard
          location={view.place}
          now={now}
          busy={pendingId !== null}
          onReport={(level) => void report(view.place.id, level, minutes)}
          minutes={minutes}
          onMinutes={setMinutes}
          t={t}
          watched={watched.includes(view.place.id)}
          onWatch={() => watch(view.place.id)}
          shuttle={shuttle}
          pattern={showPattern ? pattern : null}
          onPattern={() => setShowPattern((open) => !open)}
          onShare={() => void share(view.place)}
          copied={copied}
        />
      )}
    </>
  );
}

export default function PlacePage() {
  return (
    <Shell active="places">
      <PlaceView />
    </Shell>
  );
}
