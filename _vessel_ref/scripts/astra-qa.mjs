import { chromium } from "playwright";

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errors = [];
page.on("pageerror", (e) => errors.push("page:" + e.message));
page.on("console", (m) => {
  if (m.type() === "error") errors.push("console:" + m.text());
});

await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForTimeout(3000);
const canvasCount = await page.locator("canvas").count();
await page.screenshot({ path: "/workspace/screenshots/astra-console-2.png" });

await page.fill('input[placeholder="Speak with Astra..."]', "How do you feel right now?");
await page.click('button:has-text("SEND")');
await page.waitForTimeout(2800);
await page.screenshot({ path: "/workspace/screenshots/astra-chat.png" });

// Vessel via Open Vessel button or nav
const vesselBtns = page.getByRole("button", { name: /Vessel/i });
await vesselBtns.first().click();
await page.waitForTimeout(3000);
const canvas2 = await page.locator("canvas").count();
await page.screenshot({ path: "/workspace/screenshots/astra-vessel.png" });

// mood presets on vessel page
for (const mood of ["raw", "buoyant", "subdued"]) {
  const b = page.getByRole("button", { name: new RegExp(`^${mood}$`, "i") });
  if (await b.count()) {
    await b.click();
    await page.waitForTimeout(1200);
    await page.screenshot({ path: `/workspace/screenshots/astra-vessel-${mood}.png` });
  }
}

await page.getByRole("button", { name: /Mind/i }).first().click();
await page.waitForTimeout(800);
await page.screenshot({ path: "/workspace/screenshots/astra-mind.png" });

const mobile = await browser.newPage({
  viewport: { width: 390, height: 844 },
});
mobile.on("pageerror", (e) => errors.push("mobile:" + e.message));
await mobile.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await mobile.waitForTimeout(2000);
await mobile.screenshot({ path: "/workspace/screenshots/astra-mobile.png" });
const overflow = await mobile.evaluate(() => ({
  sw: document.documentElement.scrollWidth,
  cw: document.documentElement.clientWidth,
}));

console.log(JSON.stringify({ errors, canvasCount, canvas2, overflow }, null, 2));
await browser.close();
