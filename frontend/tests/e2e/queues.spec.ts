import { expect, test } from "@playwright/test";

const profile = {
  username: "e2e_user", points: 20, level: "newcomer", next_level: "helper", points_to_next: 30,
  streak: 1, reports: 1, badges: [{ id: "first_report", earned: true }], today_places: 1, daily_goal: 3,
};

// spec: QUEUE-12, QUEUE-50
test("the queues page shows the logo, its heading and a card for each of the 20 places", async ({ page }) => {
  await page.goto("/queues");
  await expect(page.getByRole("heading", { name: "QueueLess" })).toBeVisible();
  await expect(page.getByRole("img", { name: "Özyeğin University" })).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(20);
});

// spec: QUEUE-49
test("the menu links lead to pages that exist", async ({ page }) => {
  await page.goto("/queues");
  const nav = page.getByRole("navigation", { name: "Main" });
  await nav.getByRole("link", { name: "Leaderboard" }).click();
  await expect(page).toHaveURL(/\/queues\/leaderboard$/);
  await expect(page.getByRole("heading", { name: "Leaderboard" })).toBeVisible();
  await nav.getByRole("link", { name: "Insights" }).click();
  await expect(page.getByRole("heading", { name: "Insights" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Dining" })).toBeVisible();
  await nav.getByRole("link", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByRole("contentinfo").getByRole("link", { name: "System status" }).click();
  await expect(page).toHaveURL(/\/status$/);
});

// spec: QUEUE-52
test("a signed-out tap on a report button asks to sign in and sends no report", async ({ page }) => {
  let posts = 0;
  await page.route("**/api/queues/locations/*/reports", (route) => {
    posts += 1;
    return route.abort();
  });
  await page.goto("/queues");
  const card = page.getByRole("article", { name: "Main dining hall" });
  await card.getByRole("button", { name: "Long", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Sign in to report" })).toBeVisible();
  expect(posts).toBe(0);
});

// spec: QUEUE-51, QUEUE-53
test("signing up and reporting, with the server answers made up so nothing is stored", async ({ page }) => {
  let signedUp = false;
  await page.route("**/api/queues/auth/me", (route) =>
    signedUp ? route.fulfill({ json: profile }) : route.fulfill({ status: 401, json: { detail: "x" } }),
  );
  await page.route("**/api/queues/auth/signup", (route) => {
    signedUp = true;
    return route.fulfill({ status: 201, json: { profile, recovery_code: "ab12-cd34-ef56-0a1b-2c3d" } });
  });
  await page.route("**/api/queues/locations/1/reports", (route) =>
    route.fulfill({
      status: 201,
      json: {
        location: { id: 1, name: "Main dining hall", category: "dining", kind: "queue", building: null, note: null, info_url: null, level: 3, trend: null, confidence: "low", wait_minutes: null, report_count: 1, last_report_at: new Date().toISOString() },
        earned: { points: 20, reasons: ["report", "scout", "first_of_day"] },
        profile: { ...profile, points: 40 },
      },
    }),
  );
  await page.goto("/queues/signup");
  await page.getByLabel("Nickname").fill("e2e_user");
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByTestId("recovery-code")).toHaveText("ab12-cd34-ef56-0a1b-2c3d");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/queues$/);
  const card = page.getByRole("article", { name: "Main dining hall" });
  const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/queues/locations/1/reports"));
  await card.getByRole("button", { name: "Long", exact: true }).click();
  expect((await sent).postData()).toBe('{"level":3}');
  await expect(page.getByText("+20 points: report, scout bonus, first of the day")).toBeVisible();
});

// spec: QUEUE-18
test("the queues page says so when the backend cannot be reached", async ({ page }) => {
  await page.route("**/api/queues/locations**", (route) => route.abort());
  await page.goto("/queues");
  await expect(page.locator("main").getByRole("alert").first()).toHaveText("The backend cannot be reached.");
});

// spec: QUEUE-60
test("the web app manifest is served", async ({ request }) => {
  const found = await request.get("/manifest.webmanifest");
  expect(found.ok()).toBe(true);
  expect((await found.json()).name).toBe("QueueLess");
  expect((await request.get("/icon-192.png")).ok()).toBe(true);
  expect((await request.get("/ozu-logo.png")).ok()).toBe(true);
});
