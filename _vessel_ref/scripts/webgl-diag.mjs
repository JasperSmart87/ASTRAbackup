import { chromium } from "playwright";

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const logs = [];
page.on("console", (m) => logs.push(`[${m.type()}] ${m.text()}`));
page.on("pageerror", (e) => logs.push(`[pageerror] ${e.message}`));

await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForTimeout(4000);

const info = await page.evaluate(() => {
  const canvases = [...document.querySelectorAll("canvas")];
  return canvases.map((c, i) => {
    const gl = c.getContext("webgl2") || c.getContext("webgl") || c.getContext("webgl", { failIfMajorPerformanceCaveat: false });
    let pixel = null;
    if (gl) {
      const pixels = new Uint8Array(4);
      gl.readPixels(Math.floor(c.width/2), Math.floor(c.height/2), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      pixel = [...pixels];
    }
    // also try 2d read if it's r3f drawing buffer - won't work for webgl
    return {
      i,
      w: c.width,
      h: c.height,
      cssW: c.clientWidth,
      cssH: c.clientHeight,
      hasGl: !!gl,
      renderer: gl?.getParameter(gl.RENDERER),
      pixel,
      parent: c.parentElement?.className,
    };
  });
});

// click vessel
await page.getByRole("button", { name: /Vessel/i }).first().click();
await page.waitForTimeout(3500);
await page.screenshot({ path: "/workspace/screenshots/astra-vessel-diag.png" });

const info2 = await page.evaluate(() => {
  const c = document.querySelector("canvas");
  if (!c) return null;
  // R3F owns the context - get existing
  const gl = c.getContext("webgl2") || c.getContext("webgl");
  let samples = [];
  if (gl) {
    for (const [x,y] of [[0.5,0.5],[0.5,0.7],[0.5,0.3],[0.3,0.5],[0.7,0.5]]) {
      const pixels = new Uint8Array(4);
      gl.readPixels(Math.floor(c.width*x), Math.floor(c.height*y), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      samples.push({ x, y, p: [...pixels] });
    }
  }
  return { w: c.width, h: c.height, cssW: c.clientWidth, cssH: c.clientHeight, samples, renderer: gl?.getParameter(gl.RENDERER) };
});

console.log(JSON.stringify({ logs: logs.slice(-40), info, info2 }, null, 2));
await browser.close();
