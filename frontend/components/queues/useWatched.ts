import { useMemo } from "react";
import { KEYS, parseWatched } from "./storage";
import { useStored } from "./useStored";

// The places this browser watches, and a way to watch or stop watching one.
export function useWatched(): { watched: number[]; toggle: (id: number) => void } {
  const [raw, change] = useStored(KEYS.watched);
  const watched = useMemo(() => parseWatched(raw), [raw]);
  const toggle = (id: number) =>
    change((current) => {
      const ids = parseWatched(current);
      return JSON.stringify(ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]);
    });
  return { watched, toggle };
}
