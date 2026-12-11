import { useCallback, useSyncExternalStore } from "react";

const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

function read(key: string): string | null {
  try {
    return globalThis.localStorage.getItem(key);
  } catch {
    return null; // the browser keeps nothing (private mode): the page still works
  }
}

// A text kept in this browser. The server and the first render see null, so nothing differs.
export function useStored(key: string): [string | null, (change: (raw: string | null) => string) => void] {
  const raw = useSyncExternalStore(subscribe, () => read(key), () => null);
  const change = useCallback(
    (update: (raw: string | null) => string) => {
      try {
        globalThis.localStorage.setItem(key, update(read(key)));
      } catch {
        // nothing is kept; the choice lasts until the page closes only if the browser allows it
      }
      listeners.forEach((listener) => listener());
    },
    [key],
  );
  return [raw, change];
}
