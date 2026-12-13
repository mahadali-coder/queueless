import { afterEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import QueuesPage from "../../../app/(queues)/queues/page";
import { sample } from "./sample";
import { deferred, json, profile, reset, result, server, state } from "./stub";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

afterEach(() => {
  reset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
});

const LIST = "/api/queues/locations";
const BEST = "/api/queues/least-busy";
const A = sample({ id: 1, name: "Main dining hall" });
const B = sample({ id: 2, name: "Student Center café" });
const normal = (call: string) =>
  call.includes("least-busy") ? json({ location: null }) : json([A, B]);

// spec: QUEUE-12
test("the page shows its heading and Loading locations…, then a card for each place", async () => {
  server(normal);
  render(<QueuesPage />);
  expect(screen.getByRole("heading", { name: "QueueLess" })).toBeInTheDocument();
  expect(screen.getByText("Loading locations…")).toBeInTheDocument();
  expect(await screen.findByRole("article", { name: "Main dining hall" })).toBeInTheDocument();
  expect(screen.getByRole("article", { name: "Student Center café" })).toBeInTheDocument();
  expect(screen.queryByText("Loading locations…")).toBeNull();
});

// spec: QUEUE-14
test("a report is sent once, the card is disabled until the answer, then it shows the new status", async () => {
  state.me = profile();
  const post = deferred<Response>();
  let first = A; // what the backend lists for the first place: it changes once the report is stored
  const calls = server((call) =>
    call.startsWith("POST") ? post.promise : call.includes("least-busy") ? json({ location: null }) : json([first, B]),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Short" }));
  await waitFor(() => expect(card.getByRole("button", { name: "Short" })).toBeDisabled());
  expect(calls).toContain("POST /api/queues/locations/1/reports");
  first = sample({ id: 1, level: 2, report_count: 1, last_report_at: new Date().toISOString() });
  post.resolve(json(result(first), 201));
  await waitFor(() => expect(card.getByTestId("status")).toHaveTextContent("Short"));
  expect(card.getByRole("button", { name: "Short" })).toBeEnabled();
});

// spec: QUEUE-14 (review focus: a double tap)
test("two quick taps send one report", async () => {
  state.me = profile();
  const post = deferred<Response>();
  let first = A;
  const calls = server((call) =>
    call.startsWith("POST") ? post.promise : call.includes("least-busy") ? json({ location: null }) : json([first, B]),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  const button = card.getByRole("button", { name: "Long" });
  act(() => {
    button.click(); // both taps land before React has re-rendered the button as disabled
    button.click();
  });
  fireEvent.click(within(screen.getByRole("article", { name: "Student Center café" })).getByRole("button", { name: "Long" }));
  first = sample({ id: 1, level: 3, report_count: 1, last_report_at: new Date().toISOString() });
  post.resolve(json(result(first), 201));
  await waitFor(() => expect(card.getByTestId("status")).toHaveTextContent("Long"));
  expect(calls.filter((call) => call.startsWith("POST"))).toHaveLength(1);
});

// spec: QUEUE-15
test("the banner names the least busy place", async () => {
  server((call) => (call.includes("least-busy") ? json({ location: sample({ name: "Dorm 6 mini market", level: 1 }) }) : json([A])));
  render(<QueuesPage />);
  expect(await screen.findByText("Dorm 6 mini market")).toBeInTheDocument();
  expect(screen.getByText("Least busy now")).toBeInTheDocument();
});

// spec: QUEUE-16
test("choosing a category asks for it twice and shows only what came back", async () => {
  const calls = server((call) => {
    if (call.includes("least-busy")) return json({ location: null });
    return call.includes("category=dining") ? json([A]) : json([A, B]);
  });
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Student Center café" });
  fireEvent.click(screen.getByRole("button", { name: "Dining" }));
  await waitFor(() => expect(screen.queryByRole("article", { name: "Student Center café" })).toBeNull());
  expect(screen.getByRole("article", { name: "Main dining hall" })).toBeInTheDocument();
  expect(calls).toContain(`GET ${LIST}?category=dining`);
  expect(calls).toContain(`GET ${BEST}?category=dining`);
});

// spec: QUEUE-16, QUEUE-17 (review focus: late answers)
test("a slow answer for All does not replace the answer for Dining", async () => {
  const slow = deferred<Response>();
  server((call) => {
    if (call.includes("least-busy")) return json({ location: null });
    if (call.includes("category=dining")) return json([A]);
    return slow.promise; // the first answer, for All, comes last
  });
  render(<QueuesPage />);
  fireEvent.click(screen.getByRole("button", { name: "Dining" }));
  await screen.findByRole("article", { name: "Main dining hall" });
  slow.resolve(json([A, B]));
  await act(async () => {
    await new Promise((done) => setTimeout(done, 20));
  });
  expect(screen.queryByRole("article", { name: "Student Center café" })).toBeNull();
});

// spec: QUEUE-17
test("the page asks again every 30 seconds", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  const calls = server(normal);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Main dining hall" });
  const lists = () => calls.filter((call) => call === `GET ${LIST}`).length;
  expect(lists()).toBe(1);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30000);
  });
  expect(lists()).toBe(2);
});

// spec: QUEUE-17
test("it asks again after a report", async () => {
  state.me = profile();
  const calls = server((call) =>
    call.startsWith("POST") ? json(result(sample({ id: 1, level: 1, report_count: 1, last_report_at: new Date().toISOString() })), 201) : normal(call),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "No line" }));
  await waitFor(() => expect(calls.filter((call) => call === `GET ${LIST}`)).toHaveLength(2));
});

// spec: QUEUE-17
test("a page closed before the answer shows nothing, does not fail, and leaves no timer", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  const slow = deferred<Response>();
  server((call) => (call.includes("least-busy") ? json({ location: null }) : slow.promise));
  const { unmount } = render(<QueuesPage />);
  unmount();
  slow.resolve(json([A]));
  await new Promise((done) => setTimeout(done, 20));
  expect(screen.queryByRole("article")).toBeNull();
  expect(vi.getTimerCount()).toBe(0);
});

// spec: QUEUE-18
test("a refused call shows the alert", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("refused");
  });
  render(<QueuesPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend cannot be reached.");
});

// spec: QUEUE-18
test("a later failure keeps the last good cards and shows the alert", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  let down = false;
  server((call) => {
    if (down) throw new TypeError("refused");
    return normal(call);
  });
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Main dining hall" });
  down = true;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30000);
  });
  expect(screen.getByRole("alert")).toHaveTextContent("The backend cannot be reached.");
  expect(screen.getByRole("article", { name: "Main dining hall" })).toBeInTheDocument();
});

// spec: QUEUE-18
test("a failed report shows its alert and the card keeps its status", async () => {
  state.me = profile();
  server((call) => (call.startsWith("POST") ? json({ detail: "x" }, 500) : normal(call)));
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not send your report. Try again.");
  expect(card.getByTestId("status")).toHaveTextContent("No recent reports");
  expect(card.getByRole("button", { name: "Long" })).toBeEnabled();
});

// spec: QUEUE-16
test("tapping the category that is already chosen keeps the cards and asks for nothing", async () => {
  const calls = server(normal);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Main dining hall" });
  const before = calls.length;
  fireEvent.click(screen.getByRole("button", { name: "All" }));
  expect(screen.getByRole("article", { name: "Main dining hall" })).toBeInTheDocument();
  expect(screen.queryByText("Loading locations…")).toBeNull();
  expect(calls).toHaveLength(before);
});

// spec: QUEUE-18
test("a failed least-busy call alone also shows the alert, and the cards stay", async () => {
  server((call) => (call.includes("least-busy") ? json({ detail: "x" }, 500) : json([A, B])));
  render(<QueuesPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend cannot be reached.");
  expect(screen.getByRole("article", { name: "Main dining hall" })).toBeInTheDocument();
});

// spec: QUEUE-31
test("the button switches the page to Turkish and the choice is kept", async () => {
  server(normal);
  const { unmount } = render(<QueuesPage />);
  await screen.findByRole("article", { name: "Main dining hall" });
  fireEvent.click(screen.getByRole("button", { name: "Türkçe" }));
  expect(await screen.findByRole("button", { name: "Hepsi" })).toBeInTheDocument();
  expect(screen.getByText("Şu an en az kalabalık")).toBeInTheDocument();
  expect(localStorage.getItem("queueless.lang")).toBe("tr");
  unmount();
  render(<QueuesPage />);
  expect(await screen.findByRole("button", { name: "Hepsi" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "English" }));
  expect(await screen.findByRole("button", { name: "All" })).toBeInTheDocument();
});

// spec: QUEUE-33
test("a watched place is listed first and kept", async () => {
  server(normal);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Student Center café" });
  fireEvent.click(screen.getByRole("button", { name: "Watch: Student Center café" }));
  await waitFor(() => expect(screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Student Center café", "Main dining hall"]));
  expect(localStorage.getItem("queueless.watched")).toBe("[2]");
});

// spec: QUEUE-33
test("when a watched place turns quiet the page says so", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  localStorage.setItem("queueless.watched", "[2]");
  let level: number = 4;
  server((call) => (call.includes("least-busy") ? json({ location: null }) : json([A, sample({ id: 2, name: "Student Center café", level })])));
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Student Center café" });
  expect(screen.queryByRole("status")).toBeNull();
  level = 1;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(30000);
  });
  expect(screen.getByRole("status")).toHaveTextContent("Student Center café is now quiet");
});

// spec: QUEUE-30
test("a shuttle card shows the next departure", async () => {
  state.shuttles = [{ location_id: 5, next: "11:40", minutes: 5 }];
  server((call) => (call.includes("least-busy") ? json({ location: null }) : json([sample({ id: 5, name: "Shuttle to Kadıköy", category: "shuttle" })])));
  render(<QueuesPage />);
  expect(await screen.findByText("Next shuttle 11:40 (in 5 min)")).toBeInTheDocument();
});

// spec: QUEUE-29
test("the typical day button shows the chart of that place", async () => {
  const hours = Array.from({ length: 24 }, (_, hour) => ({ hour, average: hour === 12 ? 3.4 : null, report_count: hour === 12 ? 8 : 0 }));
  const calls = server((call) => (call.includes("/pattern") ? json({ location_id: 1, now_hour: 12, hours }) : normal(call)));
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Typical day" }));
  expect(await card.findByText("Usually busy now")).toBeInTheDocument();
  expect(calls).toContain("GET /api/queues/locations/1/pattern");
  fireEvent.click(card.getByRole("button", { name: "Hide typical day" }));
  expect(card.queryByText("Usually busy now")).toBeNull();
});

// spec: QUEUE-52
test("a signed-out visitor who taps a report button sends nothing and is asked to sign in", async () => {
  const calls = server(normal);
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  const note = await screen.findByRole("status");
  expect(note).toHaveTextContent("Sign in to report");
  expect(within(note).getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/queues/login");
  expect(within(note).getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/queues/signup");
  expect(calls.some((call) => call.startsWith("POST"))).toBe(false);
});

// spec: QUEUE-53
test("after a report the points and the reasons are said, and the header shows the new points", async () => {
  state.me = profile({ points: 55 });
  server((call) =>
    call.startsWith("POST")
      ? json(result(sample({ id: 1, level: 3, report_count: 1, last_report_at: new Date().toISOString() }), 20, ["report", "scout", "first_of_day"]), 201)
      : normal(call),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  expect(await screen.findByRole("link", { name: /ayse_k.*55 points/ })).toHaveAttribute("href", "/queues/profile");
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  expect(await screen.findByText("+20 points: report, scout bonus, first of the day")).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /ayse_k.*75 points/ })).toBeInTheDocument();
});

// spec: QUEUE-53
test("a report that comes too soon says how long to wait and keeps the card", async () => {
  state.me = profile();
  server((call) => (call.startsWith("POST") ? json({ detail: "x" }, 429, { "Retry-After": "75" }) : normal(call)));
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Please wait 75 s before reporting this place again.");
  expect(card.getByTestId("status")).toHaveTextContent("No recent reports");
});

// spec: QUEUE-53
test("a session that ended is noticed when a report is refused with 401", async () => {
  state.me = profile();
  server((call) => (call.startsWith("POST") ? json({ detail: "Sign in to report" }, 401) : normal(call)));
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  expect(await screen.findByText("Sign in to report")).toBeInTheDocument();
});

// spec: QUEUE-48
test("the campus pulse shows the average level and a tile for each category", async () => {
  server((call) =>
    call.includes("least-busy")
      ? json({ location: null })
      : json([
          sample({ id: 1, category: "dining", level: 3, report_count: 2 }),
          sample({ id: 2, category: "dining", level: 1, report_count: 1 }),
          sample({ id: 3, category: "study", kind: "crowd", level: 4, report_count: 1 }),
          sample({ id: 4, category: "sports", kind: "crowd" }),
        ]),
  );
  render(<QueuesPage />);
  const pulse = await screen.findByRole("region", { name: "Campus pulse" });
  expect(within(pulse).getByText("3 of 4 places reporting")).toBeInTheDocument();
  expect(within(pulse).getByText("Long")).toBeInTheDocument(); // 8 / 3 rounds to 3
  const tiles = within(pulse).getAllByTestId("tile");
  expect(tiles.map((tile) => tile.getAttribute("data-category"))).toEqual(["dining", "study", "sports"]);
  expect(tiles.map((tile) => tile.getAttribute("data-level"))).toEqual(["2", "4", "0"]);
});

// spec: QUEUE-58
test("the share button copies the text when the device has no share sheet", async () => {
  const written: string[] = [];
  vi.stubGlobal("navigator", { clipboard: { writeText: async (text: string) => void written.push(text) } });
  server(normal);
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Share" }));
  expect(await card.findByText("Copied")).toBeInTheDocument();
  expect(written[0]).toContain("Main dining hall: No recent reports now, on QueueLess");
  expect(written[0]).toMatch(/\/queues\/place\/1$/);
});

// spec: QUEUE-58
test("the share button uses the share sheet when there is one", async () => {
  const shared: unknown[] = [];
  vi.stubGlobal("navigator", { share: async (data: unknown) => void shared.push(data) });
  server(normal);
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Share" }));
  await waitFor(() => expect(shared).toHaveLength(1));
  expect(shared[0]).toMatchObject({ text: expect.stringContaining("Main dining hall") });
});

// spec: QUEUE-57
test("a card shows a tip from its level and trend", async () => {
  server((call) =>
    call.includes("least-busy")
      ? json({ location: null })
      : json([
          sample({ id: 1, name: "Quick", level: 1, trend: "busier" }),
          sample({ id: 2, name: "Slow", level: 4, trend: "quieter" }),
          sample({ id: 3, name: "Packed", level: 3, trend: "steady" }),
          sample({ id: 4, name: "Calm", level: 2, trend: "steady" }),
        ]),
  );
  render(<QueuesPage />);
  const tip = async (name: string) => (await screen.findByRole("article", { name })).querySelector("[data-tip]")?.textContent ?? null;
  expect(await tip("Quick")).toBe("Go now: it is getting busier");
  expect(await tip("Slow")).toBe("Worth waiting: it is getting quieter");
  expect(await tip("Packed")).toBe("Busy: try a quieter place");
  expect(await tip("Calm")).toBeNull();
});

const three = [
  sample({ id: 1, name: "Main dining hall", level: 3, report_count: 1 }),
  sample({ id: 2, name: "Student Center café", level: 1, report_count: 1, building: "Student Center" }),
  sample({ id: 3, name: "Şok Market", category: "markets", level: null, note: "Floor -3" }),
];
const withThree = (call: string) => (call.includes("least-busy") ? json({ location: null }) : json(three));

// spec: QUEUE-65
test("the search keeps the places that match, ignoring case and accents, and says when none does", async () => {
  server(withThree);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Şok Market" });
  const box = screen.getByRole("searchbox", { name: "Search places" });
  fireEvent.change(box, { target: { value: "CAFE" } });
  expect(screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Student Center café"]);
  fireEvent.change(box, { target: { value: "sok" } });
  expect(screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Şok Market"]);
  fireEvent.change(box, { target: { value: "sushi" } });
  expect(screen.queryByRole("article")).toBeNull();
  expect(screen.getByText("No place matches")).toBeInTheDocument();
  fireEvent.change(box, { target: { value: "" } });
  expect(screen.getAllByRole("article")).toHaveLength(3);
});

// spec: QUEUE-65
test("least busy first orders the places, and Default puts them back", async () => {
  server(withThree);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Şok Market" });
  const order = () => screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"));
  fireEvent.change(screen.getByRole("combobox", { name: "Sort" }), { target: { value: "least_busy" } });
  expect(order()).toEqual(["Student Center café", "Main dining hall", "Şok Market"]);
  fireEvent.change(screen.getByRole("combobox", { name: "Sort" }), { target: { value: "default" } });
  expect(order()).toEqual(["Main dining hall", "Student Center café", "Şok Market"]);
});

// spec: QUEUE-66
test("the name of a card links to the page of the place", async () => {
  server(withThree);
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Student Center café" }));
  expect(card.getByRole("link", { name: "Student Center café" })).toHaveAttribute("href", "/queues/place/2");
});

// spec: QUEUE-69
test("the refresh button asks again at once and the time of the answer is shown", async () => {
  const calls = server(withThree);
  render(<QueuesPage />);
  await screen.findByRole("article", { name: "Şok Market" });
  expect(screen.getByText(/^Updated \d\d:\d\d$/)).toBeInTheDocument();
  const before = calls.filter((call) => call === `GET ${LIST}`).length;
  fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
  await waitFor(() => expect(calls.filter((call) => call === `GET ${LIST}`)).toHaveLength(before + 1));
});

// spec: QUEUE-68
test("the daily goal is named in the message after the report that reaches it", async () => {
  state.me = profile();
  server((call) =>
    call.startsWith("POST")
      ? json(result(sample({ id: 1, level: 2, report_count: 1, last_report_at: new Date().toISOString() }), 25, ["report", "scout", "daily_goal"]), 201)
      : normal(call),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "Short" }));
  expect(await screen.findByText("+25 points: report, scout bonus, daily goal")).toBeInTheDocument();
});


// spec: QUEUE-76
test("the chosen wait goes with the next report of that card and is then cleared", async () => {
  state.me = profile();
  const bodies: string[] = [];
  server((call, init) => {
    if (!call.startsWith("POST")) return normal(call);
    bodies.push(String(init?.body));
    return json(result(sample({ id: 1, level: 3, report_count: 1, wait_minutes: 15, last_report_at: new Date().toISOString() })), 201);
  });
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  await screen.findByRole("link", { name: /ayse_k/ });
  fireEvent.click(card.getByRole("button", { name: "15 min" }));
  expect(card.getByRole("button", { name: "15 min" })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(card.getByRole("button", { name: "Long" }));
  await waitFor(() => expect(bodies).toEqual(['{"level":3,"wait_minutes":15}']));
  await waitFor(() => expect(card.getByRole("button", { name: "15 min" })).toHaveAttribute("aria-pressed", "false"));
});
