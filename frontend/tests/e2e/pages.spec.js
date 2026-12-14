import { expect, test } from "@playwright/test";

// The main pages in a real browser, against the TEST backend (sample jobs, DRY_RUN on).
// Runs at laptop size (1366x768) and phone size (Pixel 7): see playwright.config.mjs.

test.beforeEach(async ({ page, request }) => {
  // Fresh sample data, so one test (e.g. Approve) never changes what the next one sees.
  const reset = await request.post("http://localhost:8020/e2e/reset", { headers: { "X-Job-Agent": "1" } });
  expect(reset.ok()).toBe(true);
  // Any error printed in the browser console fails the test.
  page.on("console", (msg) => {
    if (msg.type() === "error") throw new Error(`console error: ${msg.text()}`);
  });
  page.on("pageerror", (err) => {
    throw err;
  });
});

const visible = (locator) => locator.locator("visible=true").first();

// On a phone the menu is folded into a "Menu" button.
async function goTo(page, name) {
  const menu = page.getByRole("button", { name: "Menu" });
  if (await menu.isVisible()) await menu.click();
  await visible(
    page.getByRole("navigation", { name: "Main" }).getByRole("link", { name, exact: true }),
  ).click();
}

test("Dashboard: DRY RUN, the most important numbers first, automatic mode", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("DRY RUN: nothing is really sent")).toBeVisible();
  const numbers = page.getByRole("region", { name: "Today at a glance" });
  await expect(numbers.getByText("Needs your review")).toBeVisible();
  await expect(numbers.getByRole("link", { name: /Needs your review\s*2/ })).toBeVisible();
  await expect(numbers.getByRole("link", { name: /Apply manually\s*2/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Automatic mode" })).toBeVisible();
});

test("Dashboard: Gulf jobs per country, linking to the Gulf filter", async ({ page }) => {
  await page.goto("/");
  const gulf = page.getByRole("region", { name: "Gulf jobs" });
  await expect(gulf.getByRole("link", { name: /UAE\s*1/ })).toBeVisible();
  await expect(gulf.getByRole("link", { name: /Qatar\s*0/ })).toBeVisible();
  await gulf.getByRole("link", { name: /Gulf jobs\s*1/ }).click();
  await expect(page).toHaveURL(/region=gulf/);
  await expect(visible(page.getByRole("link", { name: "Web Developer" }))).toBeVisible();
  await expect(visible(page.getByText("UAE · Tier 1 developer"))).toBeVisible();
  await expect(visible(page.getByText("family visa OK"))).toBeVisible();
  await expect(page.getByRole("link", { name: "Node.js Developer" })).toHaveCount(0); // India: hidden
  await page.getByRole("button", { name: "India & remote" }).click();
  await expect(visible(page.getByRole("link", { name: "Node.js Developer" }))).toBeVisible();
  await expect(page.getByRole("link", { name: "Web Developer" })).toHaveCount(0);
});

test("Dashboard: the Instahyre clicker starts OFF and in DRY-RUN", async ({ page }) => {
  await page.goto("/");
  const card = page.getByRole("heading", { name: "Instahyre clicker" }).locator("xpath=ancestor::section[1]");
  const onOff = card.getByRole("switch", { name: "Instahyre clicker OFF" });
  await expect(onOff).not.toBeChecked();
  await expect(card.getByRole("switch", { name: /DRY-RUN/ })).toBeChecked();
  await expect(card.getByText("DRY RUN", { exact: true })).toBeVisible();
  await onOff.click();
  await expect(card.getByRole("switch", { name: "Instahyre clicker ON" })).toBeChecked();
});

test("Tracker: jobs applied on websites, with applied (Instahyre)", async ({ page }) => {
  await page.goto("/tracker");
  const applied = page.getByRole("region", { name: "Applied on job websites" });
  await expect(applied.getByText("applied (Instahyre)")).toBeVisible();
  await expect(applied.getByText("Frontend Developer")).toBeVisible();
});

test("every page is one click away in the menu", async ({ page }) => {
  await page.goto("/");
  const pages = [
    ["Jobs", "Jobs"],
    ["Apply manually", "Apply manually"],
    ["Tracker", "Applications tracker"],
    ["Replies", "Replies from recruiters"],
    ["Stats", "Stats"],
    ["Dashboard", null],
  ];
  for (const [link, heading] of pages) {
    await goTo(page, link);
    if (heading) await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    else await expect(page.getByText("DRY RUN: nothing is really sent")).toBeVisible();
  }
});

test("Jobs: a tab, then the job: post left, email right, Approve", async ({ page }) => {
  await page.goto("/jobs");
  await expect(visible(page.getByRole("link", { name: "Node.js Developer" }))).toBeVisible(); // "new" tab
  await page.getByRole("button", { name: "drafted", exact: true }).click();
  await visible(page.getByRole("link", { name: "React Developer" })).click();

  await expect(page.getByRole("heading", { level: 1, name: "React Developer" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "The job post" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Your email" })).toBeVisible();
  await expect(page.getByText("We are hiring a React Developer at Acme")).toBeVisible();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText(/^Approved\./)).toBeVisible();
  await expect(page.locator("header").getByText("approved", { exact: true })).toBeVisible();
});

test("Job: editing the email enables Save edit, and Approve becomes Save & Approve", async ({ page }) => {
  await page.goto("/jobs");
  await page.getByRole("button", { name: "drafted", exact: true }).click();
  await visible(page.getByRole("link", { name: "React Developer" })).click();
  await expect(page.getByRole("button", { name: "Save edit" })).toBeDisabled();
  await page.getByLabel("Body (V2)").fill("Hi Asha,\nShort and sweet.");
  await expect(page.getByRole("button", { name: "Save & Approve" })).toBeEnabled();
  await page.getByRole("button", { name: "Save edit" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
});

test("Apply manually: filters, new tab link, I applied with Undo", async ({ page }) => {
  await page.goto("/apply");
  const items = page.getByRole("main").getByRole("listitem");
  await expect(items).toHaveCount(2); // last 14 days
  await expect(items.first()).toContainText("React Developer");
  await expect(items.first()).toContainText("New today");
  await expect(items.first()).toContainText("% match");
  await expect(items.first().getByRole("link", { name: /Open job/ })).toHaveAttribute("target", "_blank");

  await page.getByRole("button", { name: "Last 24 hours" }).click();
  await expect(items).toHaveCount(1);
  await page.getByRole("button", { name: "All" }).click();
  await expect(items).toHaveCount(2);
  await page.getByLabel("From").selectOption({ label: "Company career pages" });
  await expect(items).toHaveCount(1);
  await expect(items.first()).toContainText("Frontend Engineer");
  await page.getByLabel("From").selectOption({ label: "All sources" });
  await expect(items).toHaveCount(2);

  await items.first().getByRole("button", { name: "I applied" }).click();
  await expect(items).toHaveCount(1);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(items).toHaveCount(2);
  await items.first().getByRole("button", { name: "Skip" }).click();
  await expect(items).toHaveCount(1);
  await page.reload();
  await expect(items).toHaveCount(1); // saved on the server
});

test("Tracker, Replies and Stats show the sample data", async ({ page }) => {
  await page.goto("/tracker");
  await expect(page.getByText("hr@delta.com").first()).toBeVisible();
  await page.goto("/replies");
  await expect(page.getByText("Can we talk tomorrow at 11?")).toBeVisible();
  await page.goto("/stats");
  await expect(page.getByRole("heading", { name: /All jobs by status \(8\)/ })).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("link", { name: "apply manually", exact: true }),
  ).toBeVisible();
});

test("a missing job shows a friendly error with Retry, not a crash", async ({ page }) => {
  page.removeAllListeners("console"); // the failed request itself is logged by the browser
  await page.goto("/jobs/9999");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Job 9999 not found");
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
});
