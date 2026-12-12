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

test("Dashboard shows DRY RUN, the numbers and the sources", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("DRY RUN: nothing is really sent")).toBeVisible();
  await expect(page.getByText("Jobs found today, by source")).toBeVisible();
  await expect(page.getByText("Automatic mode")).toBeVisible();
});

test("every page is one click away in the menu", async ({ page }) => {
  await page.goto("/");
  const pages = [
    ["Jobs", "Jobs"],
    ["Apply manually", "Apply manually"],
    ["Tracker", "Applications tracker"],
    ["Replies", "Replies from recruiters"],
  ];
  for (const [link, heading] of pages) {
    await page.getByRole("navigation").getByRole("link", { name: link, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  }
});

test("Jobs: tabs filter, a row opens the job, Approve works", async ({ page }) => {
  await page.goto("/jobs");
  await expect(page.getByRole("cell", { name: "Node.js Developer" })).toBeVisible(); // the "new" tab
  await page.getByRole("button", { name: "drafted", exact: true }).click();
  await page.getByRole("cell", { name: "React Developer" }).click();

  await expect(page.getByRole("heading", { level: 1, name: "React Developer" })).toBeVisible();
  await expect(page.getByText("from linkedin")).toBeVisible();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approved. It will be sent with the next 'Send approved'.")).toBeVisible();
  await expect(page.getByText("approved", { exact: true }).first()).toBeVisible();
});

test("Apply manually: newest first, time filter, link opens in a new tab", async ({ page }) => {
  await page.goto("/apply");
  const items = page.getByRole("listitem");
  await expect(items).toHaveCount(2); // last 14 days
  await expect(items.first()).toContainText("React Developer");
  await expect(items.first()).toContainText("New today");
  const open = items.first().getByRole("link", { name: /Open job/ });
  await expect(open).toHaveAttribute("target", "_blank");

  await page.getByRole("button", { name: "Last 24 hours" }).click();
  await expect(items).toHaveCount(1);
  await page.getByRole("button", { name: "7 days" }).click();
  await expect(items).toHaveCount(1);
  await page.getByRole("button", { name: "All" }).click();
  await expect(items).toHaveCount(2);
});

test("Tracker shows the application, Replies shows the recruiter's answer", async ({ page }) => {
  await page.goto("/tracker");
  await expect(page.getByText("hr@delta.com").first()).toBeVisible();
  await page.goto("/replies");
  await expect(page.getByText("Can we talk tomorrow at 11?")).toBeVisible();
});

test("a missing job shows a friendly error, not a crash", async ({ page }) => {
  page.removeAllListeners("console"); // the failed request itself is logged by the browser
  await page.goto("/jobs/9999");
  await expect(page.getByText("Job 9999 not found")).toBeVisible();
});
