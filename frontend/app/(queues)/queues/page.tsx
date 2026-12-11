"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CategoryFilter } from "../../../components/queues/CategoryFilter";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { LocationCard } from "../../../components/queues/LocationCard";
import { fetchLeastBusy, type LeastBusyView } from "../../../components/queues/fetchLeastBusy";
import { fetchLocations } from "../../../components/queues/fetchLocations";
import { submitReport } from "../../../components/queues/submitReport";
import type { CategoryChoice, LocationStatus } from "../../../components/queues/types";

const REFRESH_MS = 30000;

export default function QueuesPage() {
  const [category, setCategory] = useState<CategoryChoice>("all");
  const [locations, setLocations] = useState<LocationStatus[] | null>(null);
  const [banner, setBanner] = useState<LeastBusyView>({ kind: "loading" });
  const [now, setNow] = useState(() => new Date());
  const [unreachable, setUnreachable] = useState(false);
  const [reportFailed, setReportFailed] = useState(false);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const pending = useRef<number | null>(null); // answers a second tap at once, before a render
  const latest = useRef(0); // only the answer of the newest refresh counts
  const chosen = useRef<CategoryChoice>("all");

  const refresh = useCallback((choice: CategoryChoice) => {
    latest.current += 1;
    const ticket = latest.current;
    void Promise.all([fetchLocations(choice), fetchLeastBusy(choice)]).then(([list, least]) => {
      if (ticket !== latest.current) return; // a newer refresh began, or the page is gone
      setUnreachable(list.kind === "error" || least.kind === "error");
      if (list.kind === "ok") setLocations(list.locations);
      setBanner(least);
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
    setLocations((shown) =>
      shown?.map((place) => (place.id === id ? result.location : place)) ?? shown,
    );
    setNow(new Date());
    refresh(chosen.current);
  }

  return (
    <main>
      <h1>QueueLess</h1>
      <p>How busy is campus right now? Tap what you see to help others.</p>
      <CategoryFilter selected={category} onSelect={choose} />
      <LeastBusyBanner category={category} view={banner} />
      {unreachable && <p role="alert">The backend cannot be reached.</p>}
      {reportFailed && <p role="alert">Could not send your report. Try again.</p>}
      {locations === null
        ? !unreachable && <p>Loading locations…</p>
        : locations.map((place) => (
            <LocationCard
              key={place.id}
              location={place}
              now={now}
              busy={pendingId !== null}
              onReport={(level) => void report(place.id, level)}
            />
          ))}
    </main>
  );
}
