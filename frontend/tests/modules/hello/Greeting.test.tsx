import { expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import { Greeting } from "../../../components/hello/Greeting";
import type { GreetingView } from "../../../components/hello/fetchGreeting";

// spec: HELLO-6, HELLO-8
test.each([
  [{ kind: "loading" }, "Asking for a greeting…"],
  [{ kind: "ok", message: "Hello, world!" }, "Hello, world!"],
  [{ kind: "empty" }, "The backend answered with nothing."],
  [{ kind: "error" }, "The backend cannot be reached."],
] as [GreetingView, string][])("%o shows its words", (view, words) => {
  render(<Greeting view={view} />);
  expect(screen.getByText(words)).toBeInTheDocument();
});

// spec: HELLO-8
test.each([
  [{ kind: "loading" }, false],
  [{ kind: "ok", message: "Hello, world!" }, false],
  [{ kind: "empty" }, true],
  [{ kind: "error" }, true],
] as [GreetingView, boolean][])("%o is an alert only when it is a problem", (view, alert) => {
  render(<Greeting view={view} />);
  expect(screen.queryByRole("alert") !== null).toBe(alert);
});
