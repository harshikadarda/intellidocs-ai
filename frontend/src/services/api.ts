import { ApiError, type ApiErrorBody } from "../types/api";
import type { HealthResponse } from "../types/health";

const DEFAULT_TIMEOUT_MS = 45_000;

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function getApiBaseUrl(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
  return raw.trim().replace(/\/+$/, "");
}

function buildUrl(path: string): string {
  const base = getApiBaseUrl();
  return base ? `${base}${path}` : path;
}

async function extractErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as ApiErrorBody;
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      return body.detail.map((item) => item.msg || "Validation error").join("; ");
    }
  } catch {
    // Non-JSON response body
  }
  if (response.status === 401) {
    return "Your session is invalid or has expired. Please sign in again.";
  }
  return `Request failed with HTTP ${response.status}`;
}

export interface RequestOptions extends RequestInit {
  token?: string | null;
  timeoutMs?: number;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { token, timeoutMs = DEFAULT_TIMEOUT_MS, signal, ...fetchOptions } = options;

  const headers = new Headers(fetchOptions.headers);
  headers.set("Accept", "application/json");
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const controller = new AbortController();
  const timeoutId = globalThis.setTimeout(() => controller.abort(), timeoutMs);

  const forwardAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", forwardAbort, { once: true });
  }

  try {
    const response = await fetch(buildUrl(path), {
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });

    if (!response.ok) {
      const message = await extractErrorMessage(response);
      if (response.status === 401 && token && unauthorizedHandler) {
        unauthorizedHandler();
      }
      throw new ApiError(message, response.status);
    }

    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(
        "Request timed out while waiting for the backend server.",
        408
      );
    }
    throw new ApiError(
      err instanceof Error
        ? `Network error: ${err.message}`
        : "Unable to reach the IntelliDocs backend server.",
      0
    );
  } finally {
    globalThis.clearTimeout(timeoutId);
    if (signal) {
      signal.removeEventListener("abort", forwardAbort);
    }
  }
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health", {
    method: "GET",
    signal,
    timeoutMs: 10_000,
  });
}

export { ApiError };
