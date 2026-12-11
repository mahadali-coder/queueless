import type { GreetingView } from "./fetchGreeting";

export function Greeting({ view }: { view: GreetingView }) {
  switch (view.kind) {
    case "loading":
      return <p>Asking for a greeting…</p>;
    case "ok":
      return <p>{view.message}</p>;
    case "empty":
      return <p role="alert">The backend answered with nothing.</p>;
    case "error":
      return <p role="alert">The backend cannot be reached.</p>;
  }
}
