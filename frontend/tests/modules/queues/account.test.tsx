import { existsSync } from "node:fs";
import { join } from "node:path";
import { afterEach, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import InsightsPage from "../../../app/(queues)/queues/insights/page";
import LeaderboardPage from "../../../app/(queues)/queues/leaderboard/page";
import LoginPage from "../../../app/(queues)/queues/login/page";
import ProfilePage from "../../../app/(queues)/queues/profile/page";
import SignupPage from "../../../app/(queues)/queues/signup/page";
import { Shell } from "../../../components/queues/Shell";
import { fetchInsights } from "../../../components/queues/fetchInsights";
import { fetchLeaderboard } from "../../../components/queues/fetchLeaderboard";
import { fetchMe } from "../../../components/queues/fetchMe";
import { signIn, signOut, signUp } from "../../../components/queues/authCalls";
import { json, profile, reset, server, state } from "./stub";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), redirect: vi.fn() }));

afterEach(() => {
  reset();
  push.mockReset();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const answer = (body: unknown, status = 200, headers: Record<string, string> = {}) => async () =>
  json(body, status, headers);
const refused = async (): Promise<Response> => {
  throw new TypeError("refused");
};

// spec: QUEUE-38
test("the session call gives the profile, signed out on 401, or an error", async () => {
  expect(await fetchMe(answer(profile()))).toEqual({ kind: "in", profile: profile() });
  expect(await fetchMe(answer({ detail: "x" }, 401))).toEqual({ kind: "out" });
  expect(await fetchMe(answer({ detail: "x" }, 500))).toEqual({ kind: "error" });
  expect(await fetchMe(answer([]))).toEqual({ kind: "error" });
  expect(await fetchMe(refused)).toEqual({ kind: "error" });
});

// spec: QUEUE-35
test("signing up posts the nickname and password and tells taken, invalid and errors apart", async () => {
  const seen: { url: string; init?: RequestInit }[] = [];
  const spy = async (url: string, init?: RequestInit) => {
    seen.push({ url, init });
    return json(profile(), 201);
  };
  expect(await signUp("ayse_k", "password123", spy)).toEqual({ kind: "ok", profile: profile() });
  expect(seen[0]?.url).toBe("/api/queues/auth/signup");
  expect(seen[0]?.init?.method).toBe("POST");
  expect(seen[0]?.init?.body).toBe('{"username":"ayse_k","password":"password123"}');
  expect(await signUp("a", "b", answer({}, 409))).toEqual({ kind: "taken" });
  expect(await signUp("a", "b", answer({}, 422))).toEqual({ kind: "invalid" });
  expect(await signUp("a", "b", answer({}, 500))).toEqual({ kind: "error" });
  expect(await signUp("a", "b", refused)).toEqual({ kind: "error" });
});

// spec: QUEUE-37
test("signing in tells a wrong password, a lock and errors apart", async () => {
  expect(await signIn("ayse_k", "password123", answer(profile()))).toEqual({ kind: "ok", profile: profile() });
  expect(await signIn("a", "b", answer({}, 401))).toEqual({ kind: "wrong" });
  expect(await signIn("a", "b", answer({}, 429))).toEqual({ kind: "locked" });
  expect(await signIn("a", "b", answer({}, 500))).toEqual({ kind: "error" });
  expect(await signIn("a", "b", refused)).toEqual({ kind: "error" });
});

// spec: QUEUE-38
test("signing out posts to the logout route", async () => {
  const seen: string[] = [];
  const spy = async (url: string, init?: RequestInit) => {
    seen.push(`${init?.method} ${url}`);
    return new Response(null, { status: 204 });
  };
  expect(await signOut(spy)).toEqual({ kind: "ok" });
  expect(seen).toEqual(["POST /api/queues/auth/logout"]);
  expect(await signOut(refused)).toEqual({ kind: "error" });
});

// spec: QUEUE-46
test("the leaderboard call asks for the period", async () => {
  const entries = [{ rank: 1, username: "ayse_k", level: "helper", points: 80 }];
  const seen: string[] = [];
  const spy = async (url: string) => {
    seen.push(url);
    return json(entries);
  };
  expect(await fetchLeaderboard("week", spy)).toEqual({ kind: "ok", entries });
  await fetchLeaderboard("all", spy);
  expect(seen).toEqual(["/api/queues/leaderboard?period=week", "/api/queues/leaderboard?period=all"]);
  expect(await fetchLeaderboard("week", answer({}, 500))).toEqual({ kind: "error" });
  expect(await fetchLeaderboard("week", answer({ no: 1 }))).toEqual({ kind: "error" });
});

// spec: QUEUE-47
test("the insights call gives the six categories", async () => {
  const items = [{ category: "dining", hours: [], busiest_hour: 12, quietest_hour: 15 }];
  expect(await fetchInsights(answer(items))).toEqual({ kind: "ok", items });
  expect(await fetchInsights(answer({}, 500))).toEqual({ kind: "error" });
  expect(await fetchInsights(answer({ no: 1 }))).toEqual({ kind: "error" });
});

const shell = () => render(<Shell active="places"><p>content</p></Shell>);

// spec: QUEUE-50
test("the header has the university's logo, linked to its site, beside the name", async () => {
  server(() => json({}));
  shell();
  const logo = screen.getByRole("img", { name: "Özyeğin University" });
  expect(logo.getAttribute("src")).toContain("ozu-logo.png");
  const link = logo.closest("a");
  expect(link).toHaveAttribute("href", "https://www.ozyegin.edu.tr");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.getByRole("heading", { name: "QueueLess" })).toBeInTheDocument();
});

// spec: QUEUE-49
test("the header links the pages and the signed-out visitor sees sign in and sign up", async () => {
  server(() => json({}));
  shell();
  const nav = within(screen.getByRole("navigation", { name: "Main" }));
  expect(nav.getByRole("link", { name: "Places" })).toHaveAttribute("href", "/queues");
  expect(nav.getByRole("link", { name: "Insights" })).toHaveAttribute("href", "/queues/insights");
  expect(nav.getByRole("link", { name: "Leaderboard" })).toHaveAttribute("href", "/queues/leaderboard");
  expect(await nav.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/queues/login");
  expect(nav.getByRole("link", { name: "Sign up" })).toHaveAttribute("href", "/queues/signup");
});

// spec: QUEUE-32
test("a signed-in user's name, level, points and streak link to the profile", async () => {
  state.me = profile();
  server(() => json({}));
  shell();
  const chip = await screen.findByRole("link", { name: /ayse_k/ });
  expect(chip).toHaveAttribute("href", "/queues/profile");
  expect(chip).toHaveTextContent("ayse_k · Helper · 55 points · 🔥 3");
  expect(screen.queryByRole("link", { name: "Sign in" })).toBeNull();
});

// spec: QUEUE-49
test("the footer links the university, the library hours, the shuttle hours and the status page", async () => {
  server(() => json({}));
  shell();
  const footer = within(screen.getByRole("contentinfo"));
  expect(footer.getByRole("link", { name: "Özyeğin University" })).toHaveAttribute("href", "https://www.ozyegin.edu.tr");
  expect(footer.getByRole("link", { name: "Library hours" })).toHaveAttribute("href", "https://library.ozyegin.edu.tr/en/opening-hours");
  expect(footer.getByRole("link", { name: "Shuttle hours" })).toHaveAttribute("href", "https://shuttle.ozyegin.edu.tr/?lang=en");
  expect(footer.getByRole("link", { name: "System status" })).toHaveAttribute("href", "/status");
});

// spec: QUEUE-49
test("every link of the app reaches a page that exists, and every other link opens in a new tab", async () => {
  for (const me of [null, profile()]) {
    state.me = me;
    server(() => json({}));
    const { container, unmount } = shell();
    await waitFor(() => expect(container.querySelector('a[href="/queues/profile"], a[href="/queues/login"]')).not.toBeNull());
    for (const link of container.querySelectorAll("a")) {
      const href = link.getAttribute("href") ?? "";
      if (href.startsWith("/")) {
        const path = href === "/status" ? "app/status/page.tsx" : `app/(queues)${href}/page.tsx`;
        expect(existsSync(join(process.cwd(), path)), `${href} has a page`).toBe(true);
      } else {
        expect(link, href).toHaveAttribute("target", "_blank");
        expect(link, href).toHaveAttribute("rel", "noopener noreferrer");
      }
    }
    unmount();
    reset();
  }
});

// spec: QUEUE-31
test("the header, the menu and the footer come in Turkish", async () => {
  localStorage.setItem("queueless.lang", "tr");
  server(() => json({}));
  shell();
  const nav = within(await screen.findByRole("navigation", { name: "Main" }));
  expect(nav.getByRole("link", { name: "Yerler" })).toBeInTheDocument();
  expect(nav.getByRole("link", { name: "Sıralama" })).toBeInTheDocument();
  expect(nav.getByRole("link", { name: "Giriş yap" })).toBeInTheDocument();
  expect(within(screen.getByRole("contentinfo")).getByRole("link", { name: "Kütüphane saatleri" })).toBeInTheDocument();
});

const fill = (nickname: string, password: string) => {
  fireEvent.change(screen.getByLabelText("Nickname"), { target: { value: nickname } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
};

// spec: QUEUE-51
test("signing in goes to the places page, and the header shows the user", async () => {
  server((call) => (call.includes("/auth/login") ? json(profile()) : json({})));
  render(<LoginPage />);
  fill("ayse_k", "password123");
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/queues"));
  expect(await screen.findByRole("link", { name: /ayse_k/ })).toBeInTheDocument();
});

// spec: QUEUE-51
test.each([
  [401, "Wrong nickname or password."],
  [429, "Too many attempts. Try again in a few minutes."],
  [500, "Something went wrong. Try again."],
] as const)("a sign in answered %i says why", async (status, words) => {
  server((call) => (call.includes("/auth/login") ? json({ detail: "x" }, status) : json({})));
  render(<LoginPage />);
  fill("ayse_k", "wrong-pass");
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(words);
  expect(push).not.toHaveBeenCalled();
});

// spec: QUEUE-51
test("the signup form says the rules and asks for no real name or email", () => {
  server(() => json({}));
  render(<SignupPage />);
  expect(screen.getByText(/3 to 20 letters, digits, _ or -/)).toBeInTheDocument();
  expect(screen.getByText(/at least 8 characters/)).toBeInTheDocument();
  expect(screen.getByText(/not your real name/i)).toBeInTheDocument();
  expect(screen.getByText(/shown on the leaderboard/i)).toBeInTheDocument();
  expect(screen.queryByLabelText(/e-?mail/i)).toBeNull();
  expect(screen.getByRole("link", { name: "Have an account? Sign in" })).toHaveAttribute("href", "/queues/login");
});

// spec: QUEUE-51
test("signing up goes to the places page; a taken nickname says so", async () => {
  server((call) => (call.includes("/auth/signup") ? json(profile(), 201) : json({})));
  const { unmount } = render(<SignupPage />);
  fill("ayse_k", "password123");
  fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/queues"));
  unmount();
  server((call) => (call.includes("/auth/signup") ? json({ detail: "x" }, 409) : json({})));
  render(<SignupPage />);
  fill("ayse_k", "password123");
  fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That nickname is taken.");
});

// spec: QUEUE-51
test("an invalid signup says to check the rules, and the forms come in Turkish", async () => {
  localStorage.setItem("queueless.lang", "tr");
  server((call) => (call.includes("/auth/signup") ? json({ detail: "x" }, 422) : json({})));
  render(<SignupPage />);
  fireEvent.change(await screen.findByLabelText("Takma ad"), { target: { value: "a" } });
  fireEvent.change(screen.getByLabelText("Şifre"), { target: { value: "short" } });
  fireEvent.click(screen.getByRole("button", { name: "Hesap oluştur" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Takma ad ve şifre kurallarına bak.");
});

// spec: QUEUE-54
test("the profile shows the level, the progress, the points, the streak, the reports and the badges", async () => {
  state.me = profile();
  server(() => json({}));
  render(<ProfilePage />);
  expect(await screen.findByRole("heading", { name: "ayse_k" })).toBeInTheDocument();
  expect(screen.getByText("Helper")).toBeInTheDocument();
  expect(screen.getByText("95 points to Regular")).toBeInTheDocument();
  const bar = screen.getByRole("progressbar");
  expect(bar).toHaveAttribute("aria-valuenow", "5"); // 55 points: 5 of the 100 between 50 and 150
  expect(screen.getByText("55 points")).toBeInTheDocument();
  expect(screen.getAllByText("3-day streak")).toHaveLength(2); // the stat, and the badge of that name
  expect(screen.getByText("7 reports sent")).toBeInTheDocument();
  const badges = screen.getAllByTestId("badge");
  expect(badges).toHaveLength(8);
  expect(badges.filter((badge) => badge.getAttribute("data-earned") === "true")).toHaveLength(2);
  expect(within(badges[0] as HTMLElement).getByText("First report")).toBeInTheDocument();
});

// spec: QUEUE-54
test("at the top level the progress is full and no next level is named", async () => {
  state.me = profile({ level: "legend", points: 1200, next_level: null, points_to_next: null });
  server(() => json({}));
  render(<ProfilePage />);
  expect(await screen.findByText("Top level reached")).toBeInTheDocument();
  expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
});

// spec: QUEUE-54
test("sign out ends the session and the profile asks to sign in", async () => {
  state.me = profile();
  const calls = server((call) => (call.includes("/auth/logout") ? new Response(null, { status: 204 }) : json({})));
  render(<ProfilePage />);
  fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  await waitFor(() => expect(calls).toContain("POST /api/queues/auth/logout"));
  expect((await screen.findAllByRole("link", { name: "Sign in" })).length).toBeGreaterThan(0);
  expect(screen.queryByRole("heading", { name: "ayse_k" })).toBeNull();
});

// spec: QUEUE-54
test("when signing out fails the page says so and stays signed in", async () => {
  state.me = profile();
  server((call) => (call.includes("/auth/logout") ? json({ detail: "x" }, 500) : json({})));
  render(<ProfilePage />);
  fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not sign out. Try again.");
  expect(screen.getByRole("heading", { name: "ayse_k" })).toBeInTheDocument();
});

// spec: QUEUE-54
test("signed out, the profile links to the sign in page", async () => {
  server(() => json({}));
  render(<ProfilePage />);
  expect(await screen.findByText("You are not signed in.")).toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "Sign in" }).some((link) => link.getAttribute("href") === "/queues/login")).toBe(true);
});

// spec: QUEUE-55
test("the leaderboard shows this week first, then all time, and marks the user", async () => {
  state.me = profile({ username: "can-ozu" });
  const board = (call: string) =>
    json(
      call.includes("period=all")
        ? [{ rank: 1, username: "zeynep_t", level: "hero", points: 450 }]
        : [
            { rank: 1, username: "ayse_k", level: "helper", points: 80 },
            { rank: 2, username: "can-ozu", level: "newcomer", points: 20 },
          ],
    );
  const calls = server((call) => (call.includes("/leaderboard") ? board(call) : json({})));
  render(<LeaderboardPage />);
  expect(screen.getByRole("button", { name: "This week" })).toHaveAttribute("aria-pressed", "true");
  const rows = await screen.findAllByTestId("row");
  expect(rows).toHaveLength(2);
  expect(rows[0]).toHaveTextContent("1ayse_kHelper80");
  expect(rows[1]).toHaveAttribute("aria-current", "true");
  expect(rows[1]).toHaveTextContent("(you)");
  fireEvent.click(screen.getByRole("button", { name: "All time" }));
  expect(await screen.findByText("zeynep_t")).toBeInTheDocument();
  expect(calls).toContain("GET /api/queues/leaderboard?period=all");
  expect(screen.getByRole("button", { name: "All time" })).toHaveAttribute("aria-pressed", "true");
});

// spec: QUEUE-55
test("an empty leaderboard invites the first points, and an error says so", async () => {
  server((call) => (call.includes("/leaderboard") ? json([]) : json({})));
  const { unmount } = render(<LeaderboardPage />);
  expect(await screen.findByText("No points yet. Be the first!")).toBeInTheDocument();
  unmount();
  server((call) => (call.includes("/leaderboard") ? json({}, 500) : json({})));
  render(<LeaderboardPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend cannot be reached.");
});

const hours = (change: Record<number, number>) =>
  Array.from({ length: 24 }, (_, hour) => ({ hour, average: change[hour] ?? null, report_count: change[hour] ? 5 : 0 }));
const insight = (category: string, busiest: number | null, quietest: number | null, change: Record<number, number> = {}) => ({
  category, hours: hours(change), busiest_hour: busiest, quietest_hour: quietest,
});

// spec: QUEUE-56
test("the insights page shows each category with its chart, busiest and quietest hour and advice", async () => {
  server((call) =>
    call.includes("/insights")
      ? json([insight("dining", 12, 15, { 12: 3.6, 15: 1.2 }), insight("markets", null, null)])
      : json({}),
  );
  render(<InsightsPage />);
  const dining = within(await screen.findByRole("region", { name: "Dining" }));
  expect(dining.getAllByTestId("bar")).toHaveLength(24);
  expect(dining.getByText("Busiest around 12:00")).toBeInTheDocument();
  expect(dining.getByText("Quietest around 15:00")).toBeInTheDocument();
  expect(dining.getByText("Best time to go: around 15:00")).toBeInTheDocument();
  const markets = within(screen.getByRole("region", { name: "Markets" }));
  expect(markets.getByText("Not enough reports yet.")).toBeInTheDocument();
});

// spec: QUEUE-56
test("the insights page says so when the backend cannot be reached, and comes in Turkish", async () => {
  localStorage.setItem("queueless.lang", "tr");
  server((call) => (call.includes("/insights") ? json({}, 500) : json({})));
  render(<InsightsPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Sunucuya ulaşılamıyor.");
});
