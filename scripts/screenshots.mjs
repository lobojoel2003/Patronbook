// Capture the README screenshots from a running Patronbook loaded with `seed_demo`.
//
//   python manage.py seed_demo --reset
//   python manage.py runserver 8000
//   node scripts/screenshots.mjs [http://127.0.0.1:8000] [docs/images]
//
// Uses the Playwright that ships with your environment (npm i -D playwright otherwise).
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
const out = process.argv[3] || "docs/images";
const scale = Number(process.env.SCALE || 2);
const year = Number(process.env.YEAR || new Date().getFullYear());
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();

async function session(username, password, colorScheme = "light") {
  const context = await browser.newContext({
    viewport: { width: 1360, height: 900 },
    deviceScaleFactor: scale,
    colorScheme,
  });
  const page = await context.newPage();
  await page.goto(`${base}/accounts/login/`);
  await page.fill("#id_username", username);
  await page.fill("#id_password", password);
  await Promise.all([page.waitForNavigation(), page.click("button[type=submit]")]);
  return { context, page };
}

async function shot(page, path, name, { fullPage = false, clip } = {}) {
  await page.goto(`${base}${path}`);
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${out}/${name}.png`, fullPage, clip });
  console.log(`saved ${out}/${name}.png`);
}

const staff = await session("bookkeeper", "patronbook-demo");
await shot(staff.page, "/", "dashboard");
await shot(staff.page, `/years/${year}/`, "fiscal-year", { fullPage: true });
await shot(staff.page, `/years/${year}/compare/`, "options-sheet", { fullPage: true });
await shot(staff.page, "/members/", "members");
await shot(staff.page, "/payouts/", "payouts");
await shot(staff.page, "/exports/", "exports");
await shot(staff.page, `/years/${year - 1}/`, "allocation-posted", { fullPage: true });
await shot(staff.page, `/years/${year}/import/`, "import");
await staff.context.close();

const member = await session("dana@juniper.example", "patronbook-demo");
await shot(member.page, `/me/${year - 1}/`, "member-statement", { fullPage: true });
await member.context.close();

const dark = await session("bookkeeper", "patronbook-demo", "dark");
await shot(dark.page, "/", "dashboard-dark");
await dark.context.close();

await browser.close();
