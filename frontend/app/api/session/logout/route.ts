import { NextResponse, type NextRequest } from "next/server";
import {
  API_URL,
  REFRESH_COOKIE,
  backendFetch,
  backendHeaders,
  clearSessionCookies,
  forbidden,
  isSameOrigin,
} from "@/lib/session";

export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) return forbidden();
  /* Revoke the refresh token in Django too, so a copy of it stops working.
   * Logout still clears the cookies if Django can't be reached. */
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (refresh) {
    await backendFetch(new URL("/api/auth/token/blacklist/", API_URL), {
      method: "POST",
      headers: backendHeaders(request, { "content-type": "application/json" }),
      body: JSON.stringify({ refresh }),
    }).catch(() => null);
  }
  const response = NextResponse.json({ authenticated: false });
  clearSessionCookies(request, response);
  return response;
}
