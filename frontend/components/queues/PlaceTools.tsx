import styles from "./queues.module.css";
import type { Strings } from "./strings";
import type { PlaceSort } from "./words";

type Props = {
  query: string;
  onQuery: (query: string) => void;
  sort: PlaceSort;
  onSort: (sort: PlaceSort) => void;
  t: Strings;
};

// A search box and the order of the places.
export function PlaceTools({ query, onQuery, sort, onSort, t }: Props) {
  return (
    <div className={styles.tools}>
      <input
        type="search"
        aria-label={t.search}
        placeholder={t.search}
        value={query}
        onChange={(event) => onQuery(event.target.value)}
      />
      <select
        aria-label={t.sortLabel}
        value={sort}
        onChange={(event) => onSort(event.target.value === "least_busy" ? "least_busy" : "default")}
      >
        <option value="default">{t.sortDefault}</option>
        <option value="least_busy">{t.sortLeastBusy}</option>
      </select>
    </div>
  );
}
