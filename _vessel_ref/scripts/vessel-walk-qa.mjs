import { chromium } from "playwright";
import { mkdirSync } from "fs";
mkdirSync("/workspace/screenshots", { recursive: true });
const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForTimeout(2000);
await page.getByRole("button", { name: "Vessel", exact: true }).click();
await page.waitForTimeout(7000);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-1.png", fullPage: false });
await page.getByRole("button", { name: "buoyant", exact: true }).click();
await page.waitForTimeout(5000);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-buoyant.png", fullPage: false });
await page.getByRole("button", { name: "raw", exact: true }).click();
await page.waitForTimeout(5000);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-raw.png", fullPage: false });
await page.getByRole("button", { name: "subdued", exact: true }).click();
await page.waitForTimeout(4000);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-subdued.png", fullPage: false });
// Dream from nav
await page.getByRole("button", { name: /Dream/i }).first().click();
await page.waitForTimeout(3500);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-dream.png", fullPage: false });
await page.setViewportSize({ width: 390, height: 844 });
await page.waitForTimeout(1500);
await page.screenshot({ path: "/workspace/screenshots/astra-walk-mobile.png", fullPage: false });
const canvas = await page.locator("canvas").count();
const actionBadge = await page.locator("text=/bounce|stroll|pace|slump|walk|dream|think|speak/i").first().textContent().catch(() => null);
console.log(JSON.stringify({ errors: errors.filter(e => !e.includes("Context Lost")).slice(0, 12), canvas, actionBadge }, null, 2));
await browser.close();
