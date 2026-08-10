import { chromium } from "playwright";
import { mkdirSync } from "fs";
mkdirSync("/workspace/screenshots", { recursive: true });
const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const logs = [];
page.on("console", (m) => logs.push(`[${m.type()}] ${m.text()}`));
page.on("pageerror", (e) => logs.push(`[pageerror] ${e.message}`));
await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 90000 });
await page.waitForTimeout(2000);
// Click Vessel nav
await page.getByRole("button", { name: /Vessel/i }).first().click();
await page.waitForTimeout(8000);
await page.screenshot({ path: "/workspace/screenshots/vessel-front.png" });
// buoyant mood for walk bounce
const buoy = page.getByRole("button", { name: /buoyant/i });
if (await buoy.count()) {
  await buoy.first().click();
  await page.waitForTimeout(4000);
}
// orbit side
const canvas = page.locator("canvas").first();
const box = await canvas.boundingBox();
if (box) {
  const cx = box.x + box.width * 0.55;
  const cy = box.y + box.height * 0.4;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 350, cy + 10, { steps: 45 });
  await page.mouse.up();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: "/workspace/screenshots/vessel-side.png" });
  // back 3/4
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 150, cy + 30, { steps: 25 });
  await page.mouse.up();
  await page.waitForTimeout(800);
  await page.screenshot({ path: "/workspace/screenshots/vessel-back.png" });
}
// inject hook: steal THREE from the module cache via import
const boneInfo = await page.evaluate(async () => {
  try {
    const THREE = await import("/node_modules/.vite/deps/three.js?v=cbcab9fe");
  } catch {}
  // Walk all canvases' __r3f if any
  const canvases = [...document.querySelectorAll("canvas")];
  const info = { canvases: canvases.length, roots: [] };
  for (const c of canvases) {
    info.roots.push(Object.keys(c).filter(k => k.includes("react") || k.includes("r3f")));
  }
  // Try to find scene via fiber memoizedProps.attach or store
  function findStore(fiber, depth=0, seen=new Set()) {
    if (!fiber || depth>100 || seen.has(fiber)) return null;
    seen.add(fiber);
    const tryVal = (v) => {
      if (!v) return null;
      if (typeof v.getState === "function") {
        const st = v.getState();
        if (st?.scene?.isScene) return st;
      }
      if (v.scene?.isScene && v.gl) return v;
      return null;
    };
    let s = fiber.memoizedState;
    while (s) {
      const r = tryVal(s.memoizedState) || tryVal(s.queue?.lastRenderedState);
      if (r) return r;
      s = s.next;
    }
    if (fiber.memoizedProps) {
      for (const k of Object.keys(fiber.memoizedProps)) {
        const r = tryVal(fiber.memoizedProps[k]);
        if (r) return r;
      }
    }
    return findStore(fiber.child, depth+1, seen) || findStore(fiber.sibling, depth+1, seen) || findStore(fiber.return, depth+1, seen);
  }
  let store = null;
  for (const c of canvases) {
    const fk = Object.keys(c).find(k => k.startsWith("__reactFiber"));
    if (fk) store = findStore(c[fk]);
    if (store) break;
  }
  if (!store) return { ...info, err: "no store" };
  const bones = {};
  store.scene.traverse(o => {
    if (o.isBone && /Bust|Hips$|Spine$|UpLeg|SkirtBack0_01|CoatSkirtBack_01/.test(o.name)) {
      bones[o.name] = { s: [o.scale.x,o.scale.y,o.scale.z].map(x=>+x.toFixed(3)) };
    }
  });
  return { ...info, bones, boneN: Object.keys(bones).length };
});
console.log(JSON.stringify({ boneInfo, logs: logs.filter(l => /error|Error|prop|bust/i.test(l)).slice(0,20) }, null, 2));
await browser.close();
