// Signs in as each local user and checks the overview page against the running app.
// Usage: node e2e/smoke-login.mjs [screenshot folder]
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";

const base = process.env.BASE_URL ?? "http://localhost:3100";
const shots = process.argv[2];
const users = readFileSync(new URL("../../.env.local-users", import.meta.url), "utf8")
  .trim()
  .split("\n")
  .map((line) => line.split(" "));

// Never hang: the whole check should take a few seconds.
setTimeout(() => (console.log("FAIL timed out"), process.exit(1)), 60_000).unref();

const browser = await chromium.launch({ channel: "chrome", headless: true });
let failed = false;
const check = (label, ok) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${label}`);
  failed ||= !ok;
};

async function signInAs([email, password], index) {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
  page.setDefaultTimeout(15_000);
  const problems = [];
  page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
  page.on("pageerror", (e) => problems.push(e.message));

  await page.goto(`${base}/dashboard`);
  check(`${email}: signed-out visitor is sent to login`, new URL(page.url()).pathname === "/login");
  await page.locator("button[type=submit]:enabled").waitFor();
  if (index === 0) {
    if (shots) await page.screenshot({ path: `${shots}/login.png` });
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill("wrong-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    check("wrong password is explained", await visible(page.getByText("Email or password is incorrect.")));
    problems.length = 0; // The browser logs the expected 400.
  }
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/dashboard");
  check(`${email}: overview loads`, await visible(page.getByText("Campaign budget")));
  check(`${email}: budget comes from the API`, await visible(page.getByText("₹50,000").first()));
  if (index === 0 && shots) {
    await page.screenshot({ path: `${shots}/overview.png` });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: `${shots}/overview-mobile.png` });
    await page.setViewportSize({ width: 1280, height: 860 });
  }
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL("**/login");
  check(`${email}: no console errors ${problems.join(" | ")}`, problems.length === 0);
}

await Promise.all(users.map(signInAs));
await browser.close();
process.exit(failed ? 1 : 0);

async function visible(locator) {
  return locator.waitFor({ timeout: 15_000 }).then(
    () => true,
    () => false,
  );
}
