import { expect, test, type Page } from "@playwright/test";
import { asFreshVisitor } from "./visitor";

asFreshVisitor();

type Snap = { counters: { id: string; current: { id: string } | null }[]; waiting: { id: string }[] };

// What the console's live queue looks like right now (same cookie as the page).
async function fingerprint(page: Page): Promise<string> {
  const res = await page.request.get("/api/console/snapshot");
  expect(res.ok()).toBeTruthy();
  const s = (await res.json()) as Snap;
  return JSON.stringify([s.counters.map((c) => c.current?.id ?? null), s.waiting.map((t) => t.id)]);
}

test("a visitor opens the live demo, runs a busy day and takes over a counter", async ({ page }) => {
  test.setTimeout(60_000);
  await page.goto("/");
  await page.getByRole("button", { name: "Open live demo" }).click();

  // building a sandbox (two weeks of history) can take a few seconds while other E2E tests run
  await expect(page.getByRole("heading", { name: "Console" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Demo time runs 10× faster")).toBeVisible();
  await expect(page.getByText(/^Demo clock \d\d:\d\d$/)).toBeVisible();

  const before = await fingerprint(page);
  await page.getByRole("button", { name: "Run a busy day" }).click();
  await expect(page.getByRole("button", { name: "Pause simulation" })).toBeVisible();
  await expect(page.getByText("Simulated", { exact: true })).toBeVisible();

  // the first tick after Run always brings a walk-in, so the queue changes right away
  await expect.poll(() => fingerprint(page), { timeout: 20_000, intervals: [1_000] }).not.toBe(before);

  await page.getByRole("button", { name: "Take over Counter 1" }).click();
  await expect(page.getByRole("button", { name: "Hand back" })).toBeVisible();
  await expect(page.getByText("Simulated", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Pause counter|Open counter/ })).toBeVisible();

  await page.getByRole("button", { name: "Pause simulation" }).click();
  await expect(page.getByRole("button", { name: "Run a busy day" })).toBeVisible();
});
