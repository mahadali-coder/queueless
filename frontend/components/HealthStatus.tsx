import type { HealthView } from "../lib/health";

export function HealthStatus({ view }: { view: HealthView }) {
  switch (view.kind) {
    case "loading":
      return <p>Checking the backend…</p>;
    case "ok":
      return <p>Backend: {view.status}</p>;
    case "empty":
      return <p role="alert">The backend answered with nothing.</p>;
    case "error":
      return <p role="alert">The backend cannot be reached.</p>;
  }
}
