export async function resolve(spec, ctx, next) {
  const root = process.env.HL_ROOT;
  if (spec === "three") return next(root + "static/js/vendor/three.module.min.js", ctx);
  if (spec.startsWith("three/addons/")) return next(root + "static/js/vendor/jsm/" + spec.slice(13), ctx);
  if (spec.startsWith("/static/")) return next(root + spec.slice(1), ctx);
  return next(spec, ctx);
}
