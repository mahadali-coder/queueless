import styles from "./queues.module.css";
import { CATEGORY_BUTTONS, type CategoryChoice } from "./types";
import type { LeastBusyView } from "./fetchLeastBusy";
import { statusWords } from "./words";

export function LeastBusyBanner({ category, view }: { category: CategoryChoice; view: LeastBusyView }) {
  if (view.kind === "error") return null;
  const chosen = CATEGORY_BUTTONS.find((button) => button.value === category);
  return (
    <section className={styles.banner}>
      <h2>Least busy now</h2>
      {category !== "all" && chosen && <p className={styles.meta}>{chosen.label}</p>}
      {view.kind === "loading" && <p>Looking for the least busy place…</p>}
      {view.kind === "ok" && view.location === null && (
        <p>No recent reports yet. Be the first to report.</p>
      )}
      {view.kind === "ok" && view.location !== null && (
        <>
          <p>
            <strong>{view.location.name}</strong>
          </p>
          <p>{statusWords(view.location.kind, view.location.level)}</p>
        </>
      )}
    </section>
  );
}
