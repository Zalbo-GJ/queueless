import { expect, test } from "@playwright/test";
import { asFreshVisitor } from "./visitor";

asFreshVisitor();

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

test("owner serves a customer who follows live on their phone", async ({ page, browser }) => {
  const email = `owner+${Date.now()}@example.com`;

  // Owner signs up.
  await page.goto("/signup");
  await page.getByLabel("Business name").fill("E2E Passport Office");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("correct-horse-battery");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/app\/settings/);

  // Open all day, every day, so the test passes at any real time.
  const hours = Object.fromEntries(DAYS.map((d) => [d, [["00:00", "23:59"]]]));
  const patched = await page.request.patch("/api/business", { data: { opening_hours: hours } });
  expect(patched.ok()).toBeTruthy();

  const me = await (await page.request.get("/api/auth/me")).json();
  const slug: string = me.business.slug;
  await page.reload();

  // Create the service and a counter serving it.
  await page.getByLabel("Name", { exact: true }).fill("Passport");
  await page.locator("#svc-prefix").fill("A");
  await page.locator("#svc-mins").fill("10");
  await page.getByRole("button", { name: "Add service" }).click();
  await expect(page.getByLabel("Services", { exact: true }).getByText("Passport")).toBeVisible();

  const addCounter = page.getByRole("form", { name: "Add counter" });
  await addCounter.getByLabel("Counter name").fill("Counter 1");
  await addCounter.getByLabel("Passport").check();
  await addCounter.getByRole("button", { name: "Add counter" }).click();
  await expect(page.getByRole("heading", { name: "Counters" }).locator("..")).toContainText("Counter 1");

  // Open the counter in the console.
  await page.goto("/app/console");
  await page.getByRole("button", { name: "Open counter" }).click();
  await expect(page.getByText("No customer at this counter")).toBeVisible();

  // Customer, in a separate browser context.
  const customerCtx = await browser.newContext();
  const customer = await customerCtx.newPage();
  await customer.goto(`/b/${slug}`);
  await customer.getByLabel("Passport").check();
  await customer.getByLabel("Your name").fill("Ira");
  await customer.getByRole("button", { name: "Join the queue" }).click();
  await expect(customer).toHaveURL(/\/t\//);
  await expect(customer.getByLabel("Ticket A-001")).toBeVisible();
  await expect(customer.getByText("You're #1 in line")).toBeVisible();

  // Customer saves their travel time and sees when to leave.
  await customer.getByLabel("How long does it take you to get here? (minutes)").fill("10");
  await customer.getByRole("button", { name: "Save" }).click();
  await expect(customer.getByText(/^Leave (by \d{2}:\d{2}|now)$/)).toBeVisible();

  // process_queue only runs in the worker: with a 10 minute trip and a first-in-line wait this
  // short, it fires leave_now into the Updates feed within its 30 s tick.
  const updates = customer.getByRole("heading", { name: "Updates" }).locator("..");
  await expect(updates).toContainText("Time to leave for E2E Passport Office", { timeout: 45_000 });

  // Owner calls next; the customer sees it live, with no reload.
  await expect(page.getByText("Ira").first()).toBeVisible();
  await page.getByRole("button", { name: "Call next" }).click();
  await expect(customer.getByText(/go to Counter 1/).first()).toBeVisible({ timeout: 2000 });

  // The worker delivers the your_turn notification into the Updates feed, live.
  await expect(updates).toContainText("It's your turn — go to Counter 1.", { timeout: 5000 });

  await page.getByRole("button", { name: "Start" }).click();
  await expect(customer.getByText(/being served at Counter 1/)).toBeVisible({ timeout: 5000 });
  await page.getByRole("button", { name: "Finish" }).click();
  await expect(customer.getByText("All done — thanks for waiting")).toBeVisible({ timeout: 5000 });

  await customerCtx.close();
});
