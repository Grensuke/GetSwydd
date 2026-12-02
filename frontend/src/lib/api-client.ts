import createClient from "openapi-fetch";

import type { components, paths } from "@/types/api";

export type UserPublic = components["schemas"]["UserPublic"];
export type AuthSessionResponse = components["schemas"]["AuthSessionResponse"];

export interface ApiErrorBody {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

export class ApiClientError extends Error {
  code: string;
  status: number;
  details: unknown;

  constructor(message: string, code: string, status: number, details: unknown = null) {
    super(message);
    this.name = "ApiClientError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export function extractApiError(error: unknown, status = 500): ApiClientError {
  if (error && typeof error === "object" && "error" in error) {
    const body = error as ApiErrorBody;
    return new ApiClientError(
      body.error?.message || "Something went wrong. Please try again.",
      body.error?.code || "API_ERROR",
      status,
      body.error?.details ?? null,
    );
  }
  return new ApiClientError("Something went wrong. Please try again.", "API_ERROR", status);
}

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let inflightRefresh: Promise<boolean> | null = null;

async function tryRefreshSession(): Promise<boolean> {
  if (!inflightRefresh) {
    inflightRefresh = (async () => {
      try {
        const res = await fetch("/api/v1/auth/refresh", {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "GetSwydd" },
        });
        return res.ok;
      } catch {
        return false;
      } finally {
        inflightRefresh = null;
      }
    })();
  }
  return inflightRefresh;
}

export const apiClient = createClient<paths>({
  baseUrl: "",
  fetch: async (input: Request) => {
    const headers = new Headers(input.headers);
    if (MUTATING_METHODS.has(input.method.toUpperCase())) {
      headers.set("X-Requested-With", "GetSwydd");
    }

    const req = new Request(input, { headers, credentials: "include" });
    const firstRes = await fetch(req.clone());

    if (
      firstRes.status === 401 &&
      !input.url.includes("/api/v1/auth/login") &&
      !input.url.includes("/api/v1/auth/refresh") &&
      !input.url.includes("/api/v1/auth/signup")
    ) {
      const refreshed = await tryRefreshSession();
      if (refreshed) {
        return fetch(req);
      }
    }
    return firstRes;
  },
});
