import { expect, test } from "@playwright/test";

// spec: WEB-7
test("the home page sends the visitor to the places page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/queues$/);
  await expect(page.getByRole("heading", { name: "QueueLess" })).toBeVisible();
});

// spec: WEB-1
test("the status page shows the backend's status", async ({ page }) => {
  await page.goto("/status");
  await expect(page.getByText(/^Backend: /)).toBeVisible();
});

// spec: WEB-2
test("the status page says so when the backend cannot be reached", async ({ page }) => {
  await page.route("**/api/health", (route) => route.abort());
  await page.goto("/status");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend cannot be reached.");
});

// spec: WEB-3
test("the status page says so when the backend answers with nothing", async ({ page }) => {
  await page.route("**/api/health", (route) => route.fulfill({ json: {} }));
  await page.goto("/status");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend answered with nothing.");
});
