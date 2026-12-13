import styles from "./queues.module.css";
import type { Strings } from "./strings";
import type { LocationStatus } from "./types";
import { pulseOf, statusWords } from "./words";

// How busy the campus is now: one line, and a coloured tile for each category.
export function Pulse({ locations, t }: { locations: LocationStatus[]; t: Strings }) {
  const pulse = pulseOf(locations);
  return (
    <section className={styles.pulse} aria-label={t.pulseTitle} data-level={String(pulse.level ?? 0)}>
      <h2>{t.pulseTitle}</h2>
      <p className={styles.pulseLine}>
        <strong>{statusWords("queue", pulse.level, t)}</strong>
      </p>
      <p className={styles.meta}>{t.pulseReporting(pulse.reporting, pulse.places)}</p>
      <div className={styles.tiles}>
        {pulse.categories.map((tile) => (
          <div key={tile.category} data-testid="tile" data-category={tile.category} data-level={String(tile.level ?? 0)} className={styles.tile}>
            <span>{t.categories[tile.category]}</span>
            <span>{`${tile.reporting}/${tile.places}`}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
