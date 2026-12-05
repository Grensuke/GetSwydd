import { NextResponse, type NextRequest } from "next/server";

import { isJwtUnexpired } from "@/lib/jwt";
import { sanitizeNextPath } from "@/lib/redirect";

const APP_PREFIXES = ["/dashboard", "/saved", "/jobs", "/notifications", "/profile", "/settings", "/onboarding"];
const AUTH_PATHS = new Set(["/login", "/signup"]);

export function proxy(request: NextRequest): NextResponse {
  const { pathname, search } = request.nextUrl;

  if (pathname.startsWith("/api/v1/")) {
    // Strip client-supplied X-Forwarded-For unless an upstream reverse proxy is explicitly trusted.
    if (process.env.TRUST_UPSTREAM_PROXY !== "true") {
      const requestHeaders = new Headers(request.headers);
      requestHeaders.delete("x-forwarded-for");
      return NextResponse.next({ request: { headers: requestHeaders } });
    }
    return NextResponse.next();
  }

  const accessToken = request.cookies.get("access_token")?.value;
  const hasSession = request.cookies.get("has_session")?.value === "1";
  const accessValid = isJwtUnexpired(accessToken);

  const isAppRoute = APP_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  if (isAppRoute) {
    if (accessValid) {
      return NextResponse.next();
    }
    const targetPath = sanitizeNextPath(`${pathname}${search}`, "/dashboard");
    if (hasSession) {
      const refreshUrl = new URL("/api/v1/auth/session", request.url);
      refreshUrl.searchParams.set("next", targetPath);
      return NextResponse.redirect(refreshUrl, 307);
    }
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("next", targetPath);
    return NextResponse.redirect(loginUrl, 307);
  }

  if (AUTH_PATHS.has(pathname)) {
    if (accessValid) {
      return NextResponse.redirect(new URL("/dashboard", request.url), 307);
    }
    if (hasSession) {
      const refreshUrl = new URL("/api/v1/auth/session", request.url);
      refreshUrl.searchParams.set("next", "/dashboard");
      return NextResponse.redirect(refreshUrl, 307);
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/api/v1/:path*",
    "/dashboard/:path*",
    "/saved/:path*",
    "/jobs/:path*",
    "/notifications/:path*",
    "/profile/:path*",
    "/settings/:path*",
    "/onboarding/:path*",
    "/login",
    "/signup",
  ],
};
