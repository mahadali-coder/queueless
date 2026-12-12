import { expect, test, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import Home from "../app/page";
import StatusPage from "../app/status/page";
import manifest from "../app/manifest";

const { redirect } = vi.hoisted(() => ({ redirect: vi.fn() }));
vi.mock("next/navigation", () => ({ redirect }));

// spec: WEB-7, QUEUE-59
test("the home page sends the visitor to the places page", () => {
  Home();
  expect(redirect).toHaveBeenCalledWith("/queues");
});

// spec: WEB-1, QUEUE-59
test("the status page shows the backend's status", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ status: "ok" })));
  render(<StatusPage />);
  expect(screen.getByText("Checking the backend…")).toBeInTheDocument();
  expect(await screen.findByText("Backend: ok")).toBeInTheDocument();
  vi.unstubAllGlobals();
});

// spec: QUEUE-60
test("the app can be added to a home screen", () => {
  const found = manifest();
  expect(found.name).toBe("QueueLess");
  expect(found.start_url).toBe("/queues");
  expect(found.display).toBe("standalone");
  expect(found.theme_color).toBe("#1f3a5f");
  expect(found.icons?.map((icon) => icon.src)).toEqual(["/icon-192.png", "/icon-512.png"]);
});
