import { afterEach, expect, test, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import HelloPage from "../../../app/(hello)/hello/page";

afterEach(() => vi.unstubAllGlobals());

// spec: HELLO-6
test("the page shows its heading, then the greeting of the backend", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ message: "Hello, world!" })));
  render(<HelloPage />);
  expect(screen.getByRole("heading", { name: "Hello" })).toBeInTheDocument();
  expect(screen.getByText("Asking for a greeting…")).toBeInTheDocument();
  expect(await screen.findByText("Hello, world!")).toBeInTheDocument();
});

// spec: HELLO-8
test("the page says so when the backend cannot be reached", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("refused");
  });
  render(<HelloPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend cannot be reached.");
});

// spec: HELLO-9
test("a page that is gone before the answer shows nothing and does not fail", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ message: "Hello, world!" })));
  const { unmount } = render(<HelloPage />);
  unmount();
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(screen.queryByText("Hello, world!")).toBeNull();
});
