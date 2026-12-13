import { expect, test, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { CategoryFilter } from "../../../components/queues/CategoryFilter";

// spec: QUEUE-16
test("seven buttons in order, the chosen one pressed, a click chooses", () => {
  const onSelect = vi.fn();
  render(<CategoryFilter selected="sports" onSelect={onSelect} />);
  expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
    "All", "Dining", "Markets", "Study", "Sports", "Services", "Shuttle",
  ]);
  expect(screen.getByRole("button", { name: "Sports" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(screen.getByRole("button", { name: "Dining" }));
  expect(onSelect).toHaveBeenCalledWith("dining");
});
