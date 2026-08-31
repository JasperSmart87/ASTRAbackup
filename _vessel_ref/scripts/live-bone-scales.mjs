import { chromium } from "playwright";

const browser = await chromium.launch({
  headless: true,
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.on("pageerror", (e) => console.log("PAGEERR", e.message));
await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForTimeout(5000);

// Patch: expose three scene from r3f by intercepting requestAnimationFrame and walking WebGLRenderer
const result = await page.evaluate(async () => {
  // Find WebGL contexts and their scenes via three.js renderer registry
  // R3F stores root on canvas.__r3f in older versions; in newer, use React fiber
  const canvas = document.querySelector("canvas");
  if (!canvas) return { err: "no canvas" };

  // Walk React fiber tree for R3F RootState
  const fiberKey = Object.keys(canvas).find((k) => k.startsWith("__reactFiber"));
  let rootState = null;
  function walk(fiber, depth = 0) {
    if (!fiber || depth > 80 || rootState) return;
    const memo = fiber.memoizedState;
    // R3F stores store in context
    let s = memo;
    while (s) {
      if (s.memoizedState && s.memoizedState.getState) {
        const st = s.memoizedState.getState();
        if (st && st.scene && st.gl) rootState = st;
      }
      if (s.queue && s.queue.lastRenderedState?.getState) {
        const st = s.queue.lastRenderedState.getState();
        if (st?.scene) rootState = st;
      }
      s = s.next;
    }
    // also check dependencies / context
    if (fiber.dependencies) {
      let d = fiber.dependencies.firstContext;
      while (d) {
        const v = d.memoizedValue;
        if (v?.getState) {
          const st = v.getState();
          if (st?.scene) rootState = st;
        }
        d = d.next;
      }
    }
    walk(fiber.child, depth + 1);
    walk(fiber.sibling, depth + 1);
  }
  walk(canvas[fiberKey]);

  if (!rootState) {
    // Try global search of all fibers from root
    const rootKey = Object.keys(document.getElementById("root") || document.body).find(k => k.startsWith("__reactContainer") || k.startsWith("__reactFiber"));
    const el = document.getElementById("root") || document.body;
    if (rootKey) walk(el[rootKey]);
  }

  if (!rootState?.scene) {
    return { err: "no r3f state", fiberKey, canvasKeys: Object.keys(canvas) };
  }

  const scene = rootState.scene;
  const out = {};
  scene.traverse((o) => {
    if (!o.isBone) return;
    if (/Bust1|Bust2|Hips$|Spine$|LeftUpLeg|SkirtBack0_01|CoatSkirtBack_01/.test(o.name)) {
      out[o.name] = {
        s: [o.scale.x, o.scale.y, o.scale.z].map((x) => +x.toFixed(3)),
        p: [o.position.x, o.position.y, o.position.z].map((x) => +x.toFixed(4)),
      };
    }
  });
  return { bones: out, boneCount: Object.keys(out).length };
});

console.log(JSON.stringify(result, null, 2));

// Orbit to side
const box = await page.locator("canvas").boundingBox();
if (box) {
  const cx = box.x + box.width * 0.6;
  const cy = box.y + box.height * 0.4;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 320, cy, { steps: 40 });
  await page.mouse.up();
  await page.waitForTimeout(1000);
  await page.screenshot({ path: "/workspace/screenshots/live-side.png" });
}
await page.screenshot({ path: "/workspace/screenshots/live-after-orbit.png" });
await browser.close();
