import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

const mockCookies = vi.hoisted(() => ({
  getAll: vi.fn(),
  get: vi.fn(),
}));

vi.mock("next/headers", () => ({
  cookies: vi.fn(async () => mockCookies),
}));

import { GET as sessionGet } from "@/app/api/v1/auth/session/route";
import { getServerSession } from "@/lib/server-auth";
import { proxy } from "@/proxy";

function buildValidJwt(): string {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" })).replace(/=/g, "");
  const payload = btoa(
    JSON.stringify({ sub: "user-1", exp: Math.floor(Date.now() / 1000) + 300 }),
  ).replace(/=/g, "");
  return `${header}.${payload}.sig`;
}

describe("/api/v1/auth/session route error & cookie handling", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("clears cookies and redirects to /login on 401 or 403 refresh rejection", async () => {
    for (const status of [401, 403]) {
      vi.stubGlobal(
        "fetch",
        vi.fn(async () => new Response(null, { status })),
      );
      const req = new NextRequest("http://localhost:3000/api/v1/auth/session?next=%2Fsaved", {
        headers: { cookie: "refresh_token=abc; has_session=1" },
      });
      const res = await sessionGet(req);
      expect(res.status).toBe(307);
      expect(res.headers.get("location")).toBe("http://localhost:3000/login?next=%2Fsaved");
      const setCookies = res.headers.getSetCookie().join("\n");
      expect(setCookies).toContain("access_token=;");
      expect(setCookies).toContain("has_session=;");
    }
  });

  it("keeps cookies and returns retryable 503 page on backend 5xx or network failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("upstream error", { status: 503 })),
    );
    const req503 = new NextRequest("http://localhost:3000/api/v1/auth/session?next=%2Fdashboard", {
      headers: { cookie: "refresh_token=abc; has_session=1" },
    });
    const res503 = await sessionGet(req503);
    expect(res503.status).toBe(503);
    expect(res503.headers.get("location")).toBeNull();
    expect(res503.headers.getSetCookie()).toEqual([]);
    const html503 = await res503.text();
    expect(html503).toContain("Try again");
    expect(html503).toContain("/api/v1/auth/session?next=%2Fdashboard");

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("ECONNREFUSED");
      }),
    );
    const reqNet = new NextRequest("http://localhost:3000/api/v1/auth/session?next=%2Fsettings");
    const resNet = await sessionGet(reqNet);
    expect(resNet.status).toBe(503);
    expect(resNet.headers.getSetCookie()).toEqual([]);
    const htmlNet = await resNet.text();
    expect(htmlNet).toContain("/api/v1/auth/session?next=%2Fsettings");
  });

  it("redirects cleanly to validated target and forwards backend Set-Cookie on 200", async () => {
    const backendHeaders = new Headers();
    backendHeaders.append("Set-Cookie", "access_token=new; Path=/; HttpOnly");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 200, headers: backendHeaders })),
    );
    const req = new NextRequest("http://localhost:3000/api/v1/auth/session?next=%2Fdashboard");
    const res = await sessionGet(req);
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://localhost:3000/dashboard");
    expect(res.headers.getSetCookie().join("\n")).toContain("access_token=new");
  });
});

describe("getServerSession temporary error guard", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("marks non-401 backend errors as temporaryError without requesting silent refresh", async () => {
    mockCookies.getAll.mockReturnValue([
      { name: "access_token", value: "tok" },
      { name: "has_session", value: "1" },
    ]);
    mockCookies.get.mockImplementation((name: string) =>
      name === "has_session" ? { name: "has_session", value: "1" } : undefined,
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("Service unavailable", { status: 503 })),
    );

    const session = await getServerSession();
    expect(session.user).toBeNull();
    expect(session.temporaryError).toBe(true);
    expect(session.needsRefresh).toBe(false);
  });
});

describe("proxy.ts auth-route and X-Forwarded-For behavior", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("allows signed-in users to access /forgot-password and /reset-password while redirecting /login", () => {
    const jwt = buildValidJwt();
    const resetReq = new NextRequest("http://localhost:3000/reset-password?token=abc", {
      headers: { cookie: `access_token=${jwt}; has_session=1` },
    });
    expect(proxy(resetReq).headers.get("location")).toBeNull();

    const forgotReq = new NextRequest("http://localhost:3000/forgot-password", {
      headers: { cookie: `access_token=${jwt}; has_session=1` },
    });
    expect(proxy(forgotReq).headers.get("location")).toBeNull();

    const loginReq = new NextRequest("http://localhost:3000/login", {
      headers: { cookie: `access_token=${jwt}; has_session=1` },
    });
    expect(proxy(loginReq).headers.get("location")).toBe("http://localhost:3000/dashboard");
  });

  it("strips client-supplied X-Forwarded-For on /api/v1/* unless TRUST_UPSTREAM_PROXY=true", () => {
    const apiReq = new NextRequest("http://localhost:3000/api/v1/auth/login", {
      method: "POST",
      headers: { "x-forwarded-for": "203.0.113.5" },
    });
    const resDefault = proxy(apiReq);
    expect(resDefault.headers.get("x-middleware-request-x-forwarded-for")).toBeNull();

    vi.stubEnv("TRUST_UPSTREAM_PROXY", "true");
    const resTrusted = proxy(apiReq);
    expect(resTrusted.headers.get("x-middleware-override-headers")).toBeNull();
  });
});
