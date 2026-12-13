import { expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import { LeastBusyBanner } from "../../../components/queues/LeastBusyBanner";
import { sample } from "./sample";

// spec: QUEUE-15
test("the banner shows the place and its status", () => {
  render(
    <LeastBusyBanner
      category="all"
      view={{ kind: "ok", location: sample({ name: "Dorm 6 mini market", level: 1 }) }}
    />,
  );
  expect(screen.getByText("Least busy now")).toBeInTheDocument();
  expect(screen.getByText("Dorm 6 mini market")).toBeInTheDocument();
  expect(screen.getByText("No line")).toBeInTheDocument();
});

// spec: QUEUE-15
test("with none, it invites the first report", () => {
  render(<LeastBusyBanner category="all" view={{ kind: "ok", location: null }} />);
  expect(screen.getByText("No recent reports yet. Be the first to report.")).toBeInTheDocument();
});

// spec: QUEUE-15, QUEUE-16
test("a chosen category is named", () => {
  render(<LeastBusyBanner category="dining" view={{ kind: "ok", location: null }} />);
  expect(screen.getByText("Dining")).toBeInTheDocument();
});
