import styles from "./queues.module.css";
import type { Strings } from "./strings";
import type { Pattern } from "./types";
import { patternSummary } from "./words";

// The typical day of a place: 24 bars, the current hour marked.
export function PatternChart({ pattern, t, summary = true }: { pattern: Pattern; t: Strings; summary?: boolean }) {
  const { usually, best } = summary ? patternSummary(pattern) : { usually: null, best: null };
  return (
    <div className={styles.pattern}>
      <div className={styles.bars}>
        {pattern.hours.map((item) => (
          <div
            key={item.hour}
            data-testid="bar"
            data-hour={item.hour}
            data-level={item.average === null ? "0" : String(Math.round(item.average))}
            aria-current={item.hour === pattern.now_hour ? "true" : undefined}
            title={`${String(item.hour).padStart(2, "0")}:00`}
            style={{ height: `${item.average === null ? 6 : Math.max(10, (item.average / 4) * 100)}%` }}
          />
        ))}
      </div>
      {usually === "busy" && <p className={styles.meta}>{t.usuallyBusy}</p>}
      {usually === "quiet" && <p className={styles.meta}>{t.usuallyQuiet}</p>}
      {best !== null && <p className={styles.meta}>{t.bestTime(best)}</p>}
    </div>
  );
}
