import { expect, test } from "@playwright/test";

// spec: WEB-1
test("the home page shows the answer of the backend", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Backend: ok")).toBeVisible();
});

// spec: WEB-2
test("the home page says so when the backend cannot be reached", async ({ page }) => {
  await page.route("**/api/health", (route) => route.abort());
  await page.goto("/");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend cannot be reached.");
});

// spec: WEB-3
test("the home page says so when the backend answers with nothing", async ({ page }) => {
  await page.route("**/api/health", (route) => route.fulfill({ json: {} }));
  await page.goto("/");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend answered with nothing.");
});
