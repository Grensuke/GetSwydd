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

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function temporaryUnavailableResponse(requestUrl: string, nextPath: string): NextResponse {
  const retryUrl = new URL("/api/v1/auth/session", requestUrl);
  retryUrl.searchParams.set("next", nextPath);
  const safeRetryHref = escapeHtml(`${retryUrl.pathname}${retryUrl.search}`);

  const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Service temporarily unavailable — GetSwydd</title>
    <style>
      body { font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; display: grid; place-items: center; min-height: 100vh; padding: 1rem; }
      main { max-width: 28rem; width: 100%; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 1.5rem; }
      h1 { font-size: 1.25rem; margin: 0 0 0.5rem; }
      p { font-size: 0.9375rem; line-height: 1.5; color: #475569; margin: 0 0 1.25rem; }
      .actions { display: flex; gap: 0.75rem; flex-wrap: wrap; }
      a.primary { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 1rem; border-radius: 8px; background: #4f46e5; color: #ffffff; text-decoration: none; font-weight: 600; font-size: 0.875rem; }
      a.secondary { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 1rem; border-radius: 8px; border: 1px solid #cbd5e1; color: #0f172a; text-decoration: none; font-weight: 500; font-size: 0.875rem; }
    </style>
  </head>
  <body>
    <main role="alert">
      <h1>Unable to reach GetSwydd right now</h1>
      <p>Your session has been kept intact. Please retry in a moment.</p>
      <div class="actions">
        <a class="primary" href="${safeRetryHref}">Try again</a>
        <a class="secondary" href="/">Back to home</a>
      </div>
    </main>
  </body>
</html>`;

  return new NextResponse(html, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    },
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
  if (forwardedFor && process.env.TRUST_UPSTREAM_PROXY === "true") {
    headers["x-forwarded-for"] = forwardedFor;
  }

  const origin = request.nextUrl.origin;
  if (origin) headers.origin = origin;

  try {
    const backendRes = await fetch(`${BACKEND_INTERNAL_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers,
      cache: "no-store",
    });

    if (backendRes.status === 401 || backendRes.status === 403) {
      const loginUrl = new URL("/login", request.url);
      loginUrl.searchParams.set("next", nextPath);
      const failRes = NextResponse.redirect(loginUrl, 307);
      failRes.headers.set("Cache-Control", "no-store");
      clearSessionCookies(failRes);
      return failRes;
    }

    if (!backendRes.ok) {
      return temporaryUnavailableResponse(request.url, nextPath);
    }

    const okRes = NextResponse.redirect(new URL(nextPath, request.url), 307);
    okRes.headers.set("Cache-Control", "no-store");
    for (const setCookie of backendRes.headers.getSetCookie()) {
      okRes.headers.append("Set-Cookie", setCookie);
    }
    return okRes;
  } catch {
    return temporaryUnavailableResponse(request.url, nextPath);
  }
}
