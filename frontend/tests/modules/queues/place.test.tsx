import { afterEach, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import PlacePage from "../../../app/(queues)/queues/place/[id]/page";
import { sample } from "./sample";
import { json, profile, reset, result, server, state } from "./stub";

const { params } = vi.hoisted(() => ({ params: { id: "1" } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useParams: () => params }));

afterEach(() => {
  reset();
  params.id = "1";
  listed = dining;
  vi.unstubAllGlobals();
  localStorage.clear();
});

const dining = sample({ id: 1, name: "Main dining hall", level: 3, report_count: 4, last_report_at: new Date().toISOString() });
const hours = Array.from({ length: 24 }, (_, hour) => ({ hour, average: hour === 12 ? 3.5 : null, report_count: hour === 12 ? 6 : 0 }));
const pattern = { location_id: 1, now_hour: 12, hours };
let listed = dining; // what the backend lists for the first place: it changes when a report is stored
const answers = (extra: (call: string) => Response | undefined = () => undefined) => (call: string) =>
  extra(call) ??
  (call.includes("/pattern") ? json(pattern) : call.includes("least-busy") ? json({ location: null }) : json([listed, sample({ id: 16, name: "Shuttle to Kadıköy", category: "shuttle" })]));

// spec: QUEUE-66
test("the page of a place shows its card with the typical day open and a link back", async () => {
  server(answers());
  render(<PlacePage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  expect(card.getByTestId("status")).toHaveTextContent("Long");
  expect(await card.findAllByTestId("bar")).toHaveLength(24);
  expect(await card.findByText("Usually busy now")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "← Back to places" })).toHaveAttribute("href", "/queues");
  expect(screen.queryByRole("article", { name: "Shuttle to Kadıköy" })).toBeNull();
});

// spec: QUEUE-66
test("the page of a shuttle shows its next departure", async () => {
  params.id = "16";
  state.shuttles = [{ location_id: 16, next: "17:00", minutes: 63 }];
  server(answers());
  render(<PlacePage />);
  expect(await screen.findByText("Next shuttle 17:00 (in 63 min)")).toBeInTheDocument();
});

// spec: QUEUE-66
test.each(["999", "abc", "0", "-1"])("an id that is not a place (%s) says place not found", async (id) => {
  params.id = id;
  server(answers());
  render(<PlacePage />);
  expect(await screen.findByText("Place not found")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "← Back to places" })).toBeInTheDocument();
});

// spec: QUEUE-66, QUEUE-18
test("when the backend cannot be reached the page says so", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("refused");
  });
  render(<PlacePage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend cannot be reached.");
});

// spec: QUEUE-66
test("a report from the page of a place is sent and the points are said", async () => {
  state.me = profile({ points: 55 });
  const calls = server(
    answers((call) => {
      if (!call.startsWith("POST")) return undefined;
      listed = { ...dining, level: 2, report_count: 5 };
      return json(result(listed, 20, ["report", "scout", "first_of_day"]), 201);
    }),
  );
  render(<PlacePage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Short" }));
  expect(await screen.findByText("+20 points: report, scout bonus, first of the day")).toBeInTheDocument();
  expect(calls).toContain("POST /api/queues/locations/1/reports");
  await waitFor(() => expect(card.getByTestId("status")).toHaveTextContent("Short"));
});

// spec: QUEUE-66, QUEUE-52
test("a signed-out visitor is asked to sign in before reporting", async () => {
  const calls = server(answers());
  render(<PlacePage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Sign in to report");
  expect(calls.some((call) => call.startsWith("POST"))).toBe(false);
});

// spec: QUEUE-66
test("a shared place links to its own page", async () => {
  const written: string[] = [];
  vi.stubGlobal("navigator", { clipboard: { writeText: async (text: string) => void written.push(text) } });
  server(answers());
  render(<PlacePage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Share" }));
  expect(await card.findByText("Copied")).toBeInTheDocument();
  expect(written[0]).toMatch(/\/queues\/place\/1$/);
});
