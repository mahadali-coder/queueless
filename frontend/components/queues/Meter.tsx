import styles from "./queues.module.css";

// A bar of 4 segments, filled up to the level. Without a level it is empty.
export function Meter({ level, label }: { level: number | null; label: string }) {
  const shown = level !== null && Number.isInteger(level) && level >= 1 && level <= 4 ? level : null;
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={1}
      aria-valuemax={4}
      aria-valuenow={shown ?? undefined}
      className={styles.meter}
    >
      {[1, 2, 3, 4].map((segment) => (
        <span
          key={segment}
          data-segment
          data-filled={shown !== null && segment <= shown ? "true" : "false"}
        />
      ))}
    </div>
  );
}
