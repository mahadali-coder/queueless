import styles from "./queues.module.css";
import { levelWords, reportSummary, statusWords } from "./words";
import type { LocationStatus } from "./types";

type Props = {
  location: LocationStatus;
  now: Date;
  busy: boolean;
  onReport: (level: number) => void;
};

export function LocationCard({ location, now, busy, onReport }: Props) {
  const summary = reportSummary(location.report_count, location.last_report_at, now);
  return (
    <article className={styles.card} aria-label={location.name}>
      <h3>{location.name}</h3>
      {location.building && <p className={styles.meta}>{location.building}</p>}
      {location.note && <p className={styles.meta}>{location.note}</p>}
      <p className={styles.status}>
        <strong data-testid="status">{statusWords(location.kind, location.level)}</strong>
      </p>
      {summary && <p className={styles.meta}>{summary}</p>}
      <div role="group" aria-label={`Report how busy ${location.name} is`} className={styles.buttons}>
        {levelWords(location.kind).map((words, index) => (
          <button key={words} type="button" disabled={busy} onClick={() => onReport(index + 1)}>
            {words}
          </button>
        ))}
      </div>
      {location.info_url && (
        <a href={location.info_url} target="_blank" rel="noopener noreferrer">
          More info
        </a>
      )}
    </article>
  );
}
