import { expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import { HealthStatus } from "../components/HealthStatus";
import type { HealthView } from "../lib/health";

// spec: WEB-1, WEB-2, WEB-3
test.each([
  [{ kind: "loading" }, "Checking the backend…"],
  [{ kind: "ok", status: "ok" }, "Backend: ok"],
  [{ kind: "empty" }, "The backend answered with nothing."],
  [{ kind: "error" }, "The backend cannot be reached."],
] as [HealthView, string][])("%o shows its words", (view, words) => {
  render(<HealthStatus view={view} />);
  expect(screen.getByText(words)).toBeInTheDocument();
});

// spec: WEB-2, WEB-3
test.each([
  [{ kind: "loading" }, false],
  [{ kind: "ok", status: "ok" }, false],
  [{ kind: "empty" }, true],
  [{ kind: "error" }, true],
] as [HealthView, boolean][])("%o is an alert: %s", (view, isAlert) => {
  render(<HealthStatus view={view} />);
  expect(screen.queryByRole("alert") !== null).toBe(isAlert);
});
