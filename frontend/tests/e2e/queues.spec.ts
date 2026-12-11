import { expect, test } from "@playwright/test";

// spec: QUEUE-12
test("the queues page shows its heading and a card for each of the 20 places", async ({ page }) => {
  await page.goto("/queues");
  await expect(page.getByRole("heading", { name: "QueueLess" })).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(20);
});

// spec: QUEUE-14
test("a tap on a report button sends the report for that place", async ({ page }) => {
  // The answer is made up, so the test leaves no report in the database.
  await page.route("**/api/queues/locations/1/reports", (route) =>
    route.fulfill({ status: 201, json: { id: 1, name: "Main dining hall", category: "dining", kind: "queue", building: null, note: null, info_url: null, level: 3, report_count: 1, last_report_at: new Date().toISOString() } }),
  );
  await page.goto("/queues");
  const card = page.getByRole("article", { name: "Main dining hall" });
  const sent = page.waitForRequest((request) => request.method() === "POST" && request.url().endsWith("/api/queues/locations/1/reports"));
  await card.getByRole("button", { name: "Long", exact: true }).click();
  expect((await sent).postData()).toBe('{"level":3}');
});

// spec: QUEUE-18
test("the queues page says so when the backend cannot be reached", async ({ page }) => {
  await page.route("**/api/queues/locations**", (route) => route.abort());
  await page.goto("/queues");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend cannot be reached.");
});
