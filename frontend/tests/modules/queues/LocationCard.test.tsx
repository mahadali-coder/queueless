import { expect, test, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { LocationCard } from "../../../components/queues/LocationCard";
import { sample } from "./sample";

const now = new Date("2026-12-11T12:00:00Z");
const show = (change = {}, busy = false, onReport = () => {}) =>
  render(<LocationCard location={sample(change)} now={now} busy={busy} onReport={onReport} />);

// spec: QUEUE-12
test("the card shows the name, the building and the note", () => {
  show();
  expect(screen.getByRole("heading", { name: "Main dining hall" })).toBeInTheDocument();
  expect(screen.getByText("Main building")).toBeInTheDocument();
  expect(screen.getByText("Usually very busy Mon–Fri 12:00–13:00 (long lines)")).toBeInTheDocument();
});

// spec: QUEUE-13
test("the status is in the words of the kind, with the reports and their age", () => {
  show({ level: 3, report_count: 3, last_report_at: "2026-12-11T11:56:00Z" });
  expect(screen.getByTestId("status")).toHaveTextContent("Long");
  expect(screen.getByText("3 reports, 4 min ago")).toBeInTheDocument();
});

// spec: QUEUE-13
test("a crowd place says Busy for level 3, and no level says no recent reports", () => {
  const { unmount } = show({ kind: "crowd", level: 3, report_count: 1, last_report_at: now.toISOString() });
  expect(screen.getByTestId("status")).toHaveTextContent("Busy");
  unmount();
  show();
  expect(screen.getByTestId("status")).toHaveTextContent("No recent reports");
});

// spec: QUEUE-14
test("four buttons with the words of the kind, and a press gives its level", () => {
  const onReport = vi.fn();
  show({}, false, onReport);
  const group = within(screen.getByRole("group", { name: "Report how busy Main dining hall is" }));
  const names = group.getAllByRole("button").map((b) => b.textContent);
  expect(names).toEqual(["No line", "Short", "Long", "Very long"]);
  fireEvent.click(screen.getByRole("button", { name: "Short" }));
  expect(onReport).toHaveBeenCalledWith(2);
});

// spec: QUEUE-14
test("while busy all four buttons are disabled", () => {
  show({}, true);
  const group = within(screen.getByRole("group", { name: "Report how busy Main dining hall is" }));
  for (const button of group.getAllByRole("button")) expect(button).toBeDisabled();
  expect(screen.getByRole("button", { name: "Typical day" })).toBeEnabled();
});

// spec: QUEUE-19
test("a link to more info opens in a new tab, and none without an address", () => {
  const { unmount } = show({ info_url: "https://shuttle.ozyegin.edu.tr/x" });
  const link = screen.getByRole("link", { name: "More info" });
  expect(link).toHaveAttribute("href", "https://shuttle.ozyegin.edu.tr/x");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  unmount();
  show();
  expect(screen.queryByRole("link", { name: "More info" })).toBeNull();
});
