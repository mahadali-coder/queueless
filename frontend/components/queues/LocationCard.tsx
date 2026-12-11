import { Meter } from "./Meter";
import { PatternChart } from "./PatternChart";
import type { PatternView } from "./fetchPattern";
import styles from "./queues.module.css";
import { STRINGS, type Strings } from "./strings";
import type { LocationStatus, ShuttleNext } from "./types";
import { levelWords, reportSummary, statusWords } from "./words";

type Props = {
  location: LocationStatus;
  now: Date;
  busy: boolean;
  onReport: (level: number) => void;
  t?: Strings;
  watched?: boolean;
  onWatch?: () => void;
  shuttle?: ShuttleNext | null;
  pattern?: PatternView | null; // null: the typical day is closed
  onPattern?: () => void;
};

const nothing = () => {};

export function LocationCard({
  location, now, busy, onReport, t = STRINGS.en, watched = false, onWatch = nothing,
  shuttle = null, pattern = null, onPattern = nothing,
}: Props) {
  const summary = reportSummary(location.report_count, location.last_report_at, now, t);
  const watchLabel = `${watched ? t.unwatch : t.watch}: ${location.name}`;
  return (
    <article
      className={styles.card}
      aria-label={location.name}
      data-level={String(location.level ?? 0)}
    >
      <div className={styles.cardHead}>
        <h3>{location.name}</h3>
        <button
          type="button"
          className={styles.star}
          aria-label={watchLabel}
          aria-pressed={watched}
          onClick={onWatch}
        >
          {watched ? "★" : "☆"}
        </button>
      </div>
      {location.building && <p className={styles.meta}>{location.building}</p>}
      {location.note && <p className={styles.meta}>{location.note}</p>}
      <Meter level={location.level} label={t.meter(location.name)} />
      <p className={styles.status}>
        <strong data-testid="status">{statusWords(location.kind, location.level, t)}</strong>
        {location.trend && <span className={styles.trend} data-trend={location.trend}>{t.trend[location.trend]}</span>}
      </p>
      {summary && <p className={styles.meta}>{summary}</p>}
      {location.category === "shuttle" && shuttle && (
        <p className={styles.shuttle}>
          {shuttle.next !== null && shuttle.minutes !== null
            ? t.nextShuttle(shuttle.next, shuttle.minutes)
            : t.noShuttleTime}
        </p>
      )}
      <div role="group" aria-label={t.reportHow(location.name)} className={styles.buttons}>
        {levelWords(location.kind, t).map((words, index) => (
          <button key={words} type="button" disabled={busy} onClick={() => onReport(index + 1)}>
            {words}
          </button>
        ))}
      </div>
      <div className={styles.more}>
        <button type="button" className={styles.link} onClick={onPattern}>
          {pattern === null ? t.typicalDay : t.hideTypicalDay}
        </button>
        {location.info_url && (
          <a href={location.info_url} target="_blank" rel="noopener noreferrer">
            {t.moreInfo}
          </a>
        )}
      </div>
      {pattern?.kind === "loading" && <p className={styles.meta}>{t.loadingPattern}</p>}
      {pattern?.kind === "error" && <p className={styles.meta}>{t.patternError}</p>}
      {pattern?.kind === "ok" && <PatternChart pattern={pattern.pattern} t={t} />}
    </article>
  );
}
