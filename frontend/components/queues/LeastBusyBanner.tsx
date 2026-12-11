import { Meter } from "./Meter";
import type { LeastBusyView } from "./fetchLeastBusy";
import styles from "./queues.module.css";
import { STRINGS, type Strings } from "./strings";
import type { CategoryChoice } from "./types";
import { statusWords } from "./words";

type Props = { category: CategoryChoice; view: LeastBusyView; t?: Strings };

// The place to go to now: a large card in the colour of its level.
export function LeastBusyBanner({ category, view, t = STRINGS.en }: Props) {
  if (view.kind === "error") return null;
  const place = view.kind === "ok" ? view.location : null;
  return (
    <section className={styles.banner} aria-label={t.leastBusy} data-level={String(place?.level ?? 0)}>
      <h2>{t.leastBusy}</h2>
      {category !== "all" && <p className={styles.meta}>{t.categories[category]}</p>}
      {view.kind === "loading" && <p>…</p>}
      {view.kind === "ok" && place === null && <p>{t.beFirst}</p>}
      {place !== null && (
        <>
          <p className={styles.bannerName}>
            <strong>{place.name}</strong>
          </p>
          {place.building && <p className={styles.meta}>{place.building}</p>}
          <Meter level={place.level} label={t.meter(place.name)} />
          <p className={styles.status}>
            <span>{statusWords(place.kind, place.level, t)}</span>
            {place.trend && <span className={styles.trend} data-trend={place.trend}>{t.trend[place.trend]}</span>}
          </p>
        </>
      )}
    </section>
  );
}
