import Link from "next/link";
import { Meter } from "./Meter";
import { PatternChart } from "./PatternChart";
import type { PatternView } from "./fetchPattern";
import styles from "./queues.module.css";
import { STRINGS, type Strings } from "./strings";
import type { LocationStatus, ShuttleNext } from "./types";
import { levelWords, reportSummary, statusWords, tipFor } from "./words";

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
  onShare?: () => void;
  copied?: boolean;
  minutes?: number | null; // the wait the person chose for the next report
  onMinutes?: (minutes: number | null) => void;
};

const WAIT_CHOICES = [5, 10, 15, 20, 30] as const;

const nothing = () => {};

export function LocationCard({
  location, now, busy, onReport, t = STRINGS.en, watched = false, onWatch = nothing,
  shuttle = null, pattern = null, onPattern = nothing, onShare = nothing, copied = false, minutes = null, onMinutes = nothing,
}: Props) {
  const summary = reportSummary(location.report_count, location.last_report_at, now, t);
  const tip = tipFor(location);
  const watchLabel = `${watched ? t.unwatch : t.watch}: ${location.name}`;
  return (
    <article
      className={styles.card}
      aria-label={location.name}
      data-level={String(location.level ?? 0)}
    >
      <div className={styles.cardHead}>
        <h3>
          <Link href={`/queues/place/${location.id}`}>{location.name}</Link>
        </h3>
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
      {(location.confidence === "low" || location.confidence === "mixed") && (
        <p className={styles.confidence} data-confidence={location.confidence}>
          {location.confidence === "low" ? t.lowConfidence : t.mixedReports}
        </p>
      )}
      {location.wait_minutes !== null && <p className={styles.wait}>{t.aboutWait(location.wait_minutes)}</p>}
      {tip && <p className={styles.tip} data-tip>{t.tips[tip]}</p>}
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
      {location.kind === "queue" && (
        <div role="group" aria-label={t.waitLabel} className={styles.waitChoices}>
          <span>{t.waitLabel}</span>
          {WAIT_CHOICES.map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={minutes === choice}
              onClick={() => onMinutes(minutes === choice ? null : choice)}
            >
              {t.waitChoice(choice)}
            </button>
          ))}
        </div>
      )}
      <div className={styles.more}>
        <button type="button" className={styles.link} onClick={onPattern}>
          {pattern === null ? t.typicalDay : t.hideTypicalDay}
        </button>
        <button type="button" className={styles.link} onClick={onShare}>
          {copied ? t.copied : t.share}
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
