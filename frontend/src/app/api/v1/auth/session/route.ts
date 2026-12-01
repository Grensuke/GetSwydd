import { NextResponse, type NextRequest } from "next/server";

import { sanitizeNextPath } from "@/lib/redirect";

const BACKEND_INTERNAL_URL = process.env.BACKEND_INTERNAL_URL || "http://localhost:8000";

function clearSessionCookies(res: NextResponse): void {
  const secure = process.env.COOKIE_SECURE === "true";
  res.cookies.set("access_token", "", {
    httpOnly: true,
    sameSite: "lax",
    secure,
    path: "/",
    maxAge: 0,
  });
  res.cookies.set("has_session", "", {
    httpOnly: false,
    sameSite: "lax",
    secure,
    path: "/",
    maxAge: 0,
  });
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  const nextPath = sanitizeNextPath(request.nextUrl.searchParams.get("next"), "/dashboard");
  const cookieHeader = request.headers.get("cookie") || "";
  const forwardedFor = request.headers.get("x-forwarded-for");

  const headers: Record<string, string> = {
    "X-Requested-With": "GetSwydd",
  };
  if (cookieHeader) headers.cookie = cookieHeader;
  if (forwardedFor) headers["x-forwarded-for"] = forwardedFor;

  const origin = request.nextUrl.origin;
  if (origin) headers.origin = origin;

  try {
    const backendRes = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers,
      cache: "no-store",
    });

    if (!backendRes.ok) {
      const loginUrl = new URL("/login", request.url);
      loginUrl.searchParams.set("next", nextPath);
      const failRes = NextResponse.redirect(loginUrl, 307);
      failRes.headers.set("Cache-Control", "no-store");
      clearSessionCookies(failRes);
      return failRes;
    }

    const okRes = NextResponse.redirect(new URL(nextPath, request.url), 307);
    okRes.headers.set("Cache-Control", "no-store");
    for (const setCookie of backendRes.headers.getSetCookie()) {
      okRes.headers.append("Set-Cookie", setCookie);
    }
    return okRes;
  } catch {
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("next", nextPath);
    const errRes = NextResponse.redirect(loginUrl, 307);
    errRes.headers.set("Cache-Control", "no-store");
    clearSessionCookies(errRes);
    return errRes;
  }
}
