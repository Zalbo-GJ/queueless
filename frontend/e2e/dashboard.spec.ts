import { expect, test, type Response } from "@playwright/test";
import { asFreshVisitor } from "./visitor";

asFreshVisitor();

const DAY_MS = 24 * 60 * 60 * 1000;

function isLastSevenDays(r: Response): boolean {
  const url = new URL(r.url());
  if (url.pathname !== "/api/dashboard" || r.request().method() !== "GET") return false;
  const from = url.searchParams.get("from");
  const to = url.searchParams.get("to");
  if (!from || !to) return false;
  return Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`) === 6 * DAY_MS;
}

test("demo owner sees the dashboard filled with seeded history", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await page.getByRole("link", { name: "Dashboard" }).click();

  // Wait for the 7-day response itself: until it lands, keepPreviousData shows Today's numbers.
  const weekResponse = page.waitForResponse(isLastSevenDays);
  const lastSeven = page.getByRole("button", { name: "Last 7 days" });
  await lastSeven.click();
  const week = await (await weekResponse).json();
  await expect(lastSeven).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Updating…")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Dashboard results" })).toHaveAttribute("aria-busy", "false");

  // The tiles now show the 7-day period, not Today's.
  const tickets = page.locator("[data-tile]").filter({ hasText: "Tickets" });
  await expect(tickets.locator("dd")).toHaveText(String(week.kpis.tickets));
  expect(week.kpis.avg_wait_s).not.toBeNull();
  const avgWait = page.locator("[data-tile]").filter({ hasText: "Average wait" });
  await expect(avgWait.locator("dd")).not.toHaveText("—");

  await expect(page.getByRole("heading", { name: "Queue length through the day" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Served per hour" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Predicted vs actual wait" })).toBeVisible();
  await expect(page.getByText("Not enough data yet.")).toHaveCount(0);
});
