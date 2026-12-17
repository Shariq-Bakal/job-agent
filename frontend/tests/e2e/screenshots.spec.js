import { test } from "@playwright/test";

// Screenshots of every page at laptop and phone size, for the docs:
//   npm run screenshots   ->   docs/screenshots/<page>-<laptop|phone>.png
// Skipped in normal test runs (make check).
test.skip(!process.env.SCREENSHOTS, "only with npm run screenshots");

const PAGES = [
  ["home", "/", "Emails sent today"],
  ["drafts", "/drafts", "Full Stack Developer"],
  ["settings", "/settings", "Emails per day (max)"],
  ["jobs", "/jobs?status=drafted", "React Developer"],
  ["job-detail", "/jobs/1", "Your email"],
  ["apply-manually", "/apply", "Zeta Software"],
  ["tracker", "/tracker", "hr@delta.com"],
  ["replies", "/replies", "Can we talk tomorrow at 11?"],
  ["stats", "/stats", "All jobs by status"],
];

test.beforeAll(async ({ request }) => {
  await request.post("http://localhost:8020/e2e/reset", { headers: { "X-Job-Agent": "1" } });
});

for (const [name, path, waitFor] of PAGES) {
  test(name, async ({ page }, info) => {
    await page.goto(path);
    await page.getByText(waitFor).locator("visible=true").first().waitFor();
    await page.screenshot({
      path: `../docs/screenshots/${name}-${info.project.name}.png`,
      fullPage: true,
      animations: "disabled",
    });
  });
}
