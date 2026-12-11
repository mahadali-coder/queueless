import { expect, test } from "@playwright/test";

// spec: HELLO-6
test("the hello page shows the greeting of the backend", async ({ page }) => {
  await page.goto("/hello");
  await expect(page.getByRole("heading", { name: "Hello" })).toBeVisible();
  await expect(page.getByText("Hello, world!")).toBeVisible();
});

// spec: HELLO-8
test("the hello page says so when the backend cannot be reached", async ({ page }) => {
  await page.route("**/api/hello", (route) => route.abort());
  await page.goto("/hello");
  await expect(page.locator("main").getByRole("alert")).toHaveText("The backend cannot be reached.");
});
