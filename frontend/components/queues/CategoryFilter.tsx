import styles from "./queues.module.css";
import { STRINGS, type Strings } from "./strings";
import { CATEGORY_BUTTONS, type CategoryChoice } from "./types";

type Props = { selected: CategoryChoice; onSelect: (category: CategoryChoice) => void; t?: Strings };

export function CategoryFilter({ selected, onSelect, t = STRINGS.en }: Props) {
  return (
    <div role="group" aria-label="Category" className={styles.filter}>
      {CATEGORY_BUTTONS.map(({ value }) => (
        <button key={value} type="button" aria-pressed={value === selected} onClick={() => onSelect(value)}>
          {t.categories[value]}
        </button>
      ))}
    </div>
  );
}
