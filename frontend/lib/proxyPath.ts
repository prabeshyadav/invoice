/* Normalises a proxied /api/* path the same way the forwarded URL is parsed.
 *
 * The token blocklist must compare against this, not the raw slug. The WHATWG
 * URL parser treats percent-encoded dots as dot segments, so a request to
 * /api/%252e/auth/token/ is decoded once by Next.js to %2e and then forwards to
 * /api/auth/token/. Normalising here closes that bypass. */
export function backendPath(slug: string[]): string {
  const pathname = new URL(`/api/${slug.join("/")}`, "http://backend.invalid").pathname;
  return pathname.replace(/^\/api\/?/, "").replace(/\/+$/, "");
}
