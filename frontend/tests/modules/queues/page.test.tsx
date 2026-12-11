import { afterEach, expect, test, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import QueuesPage from "../../../app/(queues)/queues/page";
import { sample } from "./sample";

afterEach(() => {
  shuttles = [];
  vi.unstubAllGlobals();
  vi.useRealTimers();
  localStorage.clear();
});

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const LIST = "/api/queues/locations";
const BEST = "/api/queues/least-busy";
const A = sample({ id: 1, name: "Main dining hall" });
const B = sample({ id: 2, name: "Student Center café" });

function deferred<T>() {
  let resolve: (value: T) => void = () => {};
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

// Stubs fetch; `answer` gets "METHOD url" and the body, and every call is kept in `calls`.
let shuttles: unknown = [];
function server(answer: (call: string, init?: RequestInit) => Response | Promise<Response>) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const call = `${init?.method ?? "GET"} ${url}`;
    calls.push(call);
    return call.includes("next-shuttles") ? json(shuttles) : answer(call, init);
  });
  return calls;
}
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
  const post = deferred<Response>();
  let first = A; // what the backend lists for the first place: it changes once the report is stored
  const calls = server((call) =>
    call.startsWith("POST") ? post.promise : call.includes("least-busy") ? json({ location: null }) : json([first, B]),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  fireEvent.click(card.getByRole("button", { name: "Short" }));
  await waitFor(() => expect(card.getByRole("button", { name: "Short" })).toBeDisabled());
  expect(calls).toContain("POST /api/queues/locations/1/reports");
  first = sample({ id: 1, level: 2, report_count: 1, last_report_at: new Date().toISOString() });
  post.resolve(json(first, 201));
  await waitFor(() => expect(card.getByTestId("status")).toHaveTextContent("Short"));
  expect(card.getByRole("button", { name: "Short" })).toBeEnabled();
});

// spec: QUEUE-14 (review focus: a double tap)
test("two quick taps send one report", async () => {
  const post = deferred<Response>();
  let first = A;
  const calls = server((call) =>
    call.startsWith("POST") ? post.promise : call.includes("least-busy") ? json({ location: null }) : json([first, B]),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  const button = card.getByRole("button", { name: "Long" });
  act(() => {
    button.click(); // both taps land before React has re-rendered the button as disabled
    button.click();
  });
  fireEvent.click(within(screen.getByRole("article", { name: "Student Center café" })).getByRole("button", { name: "Long" }));
  first = sample({ id: 1, level: 3, report_count: 1, last_report_at: new Date().toISOString() });
  post.resolve(json(first, 201));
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
  const calls = server((call) =>
    call.startsWith("POST") ? json(sample({ id: 1, level: 1, report_count: 1, last_report_at: new Date().toISOString() }), 201) : normal(call),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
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
  server((call) => (call.startsWith("POST") ? json({ detail: "x" }, 500) : normal(call)));
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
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

// spec: QUEUE-32
test("the helper level counts the reports this browser sent, and a failed one adds none", async () => {
  localStorage.setItem("queueless.reports", "4");
  let failing = true;
  server((call) =>
    call.startsWith("POST")
      ? failing ? json({ detail: "x" }, 500) : json(sample({ id: 1, level: 1, report_count: 1, last_report_at: new Date().toISOString() }), 201)
      : normal(call),
  );
  render(<QueuesPage />);
  const card = within(await screen.findByRole("article", { name: "Main dining hall" }));
  expect(screen.getByText("Newcomer · 4 reports sent")).toBeInTheDocument();
  fireEvent.click(card.getByRole("button", { name: "No line" }));
  await screen.findByRole("alert");
  expect(screen.getByText("Newcomer · 4 reports sent")).toBeInTheDocument();
  failing = false;
  fireEvent.click(card.getByRole("button", { name: "No line" }));
  expect(await screen.findByText("Helper · 5 reports sent")).toBeInTheDocument();
  expect(localStorage.getItem("queueless.reports")).toBe("5");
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
  shuttles = [{ location_id: 5, next: "11:40", minutes: 5 }];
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
