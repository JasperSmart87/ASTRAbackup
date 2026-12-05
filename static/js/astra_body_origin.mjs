/** Body heartbeat/observe posts use a sibling host so they do not share
 * Chrome's six-connection HTTP/1.1 pool with the dashboard EventSource.
 *
 * Chrome counts 127.0.0.1 and localhost as different hosts:
 * https://developer.chrome.com/docs/devtools/network/reference/#connection-count
 */
export function siblingBodyOrigin(loc = (typeof location !== "undefined" ? location : null)) {
  if (!loc) return "";
  const host = loc.hostname;
  const port = loc.port || (loc.protocol === "https:" ? "443" : "80");
  const proto = loc.protocol;
  if (host === "127.0.0.1") return proto + "//localhost:" + port;
  if (host === "localhost" || host === "[::1]" || host === "::1") return proto + "//127.0.0.1:" + port;
  return loc.origin;
}

export function bodyApiUrl(path, loc) {
  const p = path.startsWith("/") ? path : "/" + path;
  const origin = siblingBodyOrigin(loc);
  return (origin || "") + p;
}
