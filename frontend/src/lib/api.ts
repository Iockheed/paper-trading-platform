// Minimal typed client for the local FastAPI backend.
// State-changing requests carry the X-Requested-With header that the backend requires
// (CSRF protection); requests are same-origin only and never include third-party hosts.

const CSRF_HEADER = "X-Requested-With";
const CSRF_VALUE = "paper-trading-lab";

export class ApiError extends Error {
  readonly status: number;
  readonly details: string[];

  constructor(status: number, details: string[]) {
    super(details[0] ?? `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

function extractDetails(payload: unknown, status: number): string[] {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") return [detail];
    if (Array.isArray(detail)) {
      return detail.map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) return String((item as { msg: unknown }).msg);
        return JSON.stringify(item);
      });
    }
  }
  if (status === 429) return ["Too many requests. Please wait a moment and retry."];
  if (status >= 500) return ["The local server reported an internal error. See System Logs for details."];
  return [`Request failed (${status}).`];
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  let payload: BodyInit | undefined;
  if (method !== "GET") headers[CSRF_HEADER] = CSRF_VALUE;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let response: Response;
  try {
    response = await fetch(path, { method, headers, body: payload, credentials: "same-origin", signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, ["Cannot reach the local server. Is the backend running?"]);
  }
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!response.ok) throw new ApiError(response.status, extractDetails(data, response.status));
  return data as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, undefined, signal),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
  upload: <T>(path: string, form: FormData) => request<T>("POST", path, form),
};

export function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function errorMessages(error: unknown): string[] {
  if (error instanceof ApiError) return error.details;
  if (error instanceof Error) return [error.message];
  return ["Unexpected error."];
}

/** Client-generated idempotency key for orders (the backend de-duplicates on it). */
export function newClientOrderId(prefix = "ui"): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return `${prefix}-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}
