import styles from "./queues.module.css";
import { CATEGORY_BUTTONS, type CategoryChoice } from "./types";

type Props = { selected: CategoryChoice; onSelect: (category: CategoryChoice) => void };

export function CategoryFilter({ selected, onSelect }: Props) {
  return (
    <div role="group" aria-label="Category" className={styles.filter}>
      {CATEGORY_BUTTONS.map(({ value, label }) => (
        <button key={value} type="button" aria-pressed={value === selected} onClick={() => onSelect(value)}>
          {label}
        </button>
      ))}
    </div>
  );
}
