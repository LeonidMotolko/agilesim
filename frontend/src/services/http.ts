import { getAuth } from "./authStorage";

/** In development Vite proxies /api to the backend; in production nginx does. */
export const API_BASE = "/api/v1";

/** Fired on window when the server rejects the access token, so the app can sign out. */
export const UNAUTHORIZED_EVENT = "agilesim:unauthorized";

/** An error answer of the API, or a failure to reach it (status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function toApiError(status: number, payload: unknown): ApiError {
  const error = isRecord(payload) && isRecord(payload.error) ? payload.error : null;
  const code = typeof error?.code === "string" ? error.code : "http_error";
  const message = typeof error?.message === "string" ? error.message : `Request failed (${status})`;
  return new ApiError(status, code, message, error?.details);
}

export interface RequestOptions {
  body?: unknown;
  signal?: AbortSignal;
  /** Send the access token (default). Public endpoints and sign-in turn it off. */
  auth?: boolean;
}

export async function request<T>(
  method: string,
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = options.auth === false ? null : (getAuth()?.token ?? null);
  if (token !== null) {
    headers.Authorization = `Bearer ${token}`;
  }
  let body: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body,
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError(0, "network_error", "Cannot reach the server");
  }

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && token !== null) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw toApiError(response.status, payload);
  }
  return payload as T;
}

/**
 * Opens a stream of Server-Sent Events (live updates) and resolves to its body once the server
 * has answered. EventSource cannot send the Authorization header, and the token must never go
 * into the address (it would end up in proxy logs), so this is a plain fetch whose body the
 * caller reads as it arrives (`readEvents` in sse.ts). Fails with an ApiError like `request`; an
 * answer that is not an event stream (a proxy's page, say) fails too, so the caller falls back
 * to polling instead of waiting for events that never come.
 */
export async function openStream(
  path: string,
  signal: AbortSignal,
): Promise<ReadableStream<Uint8Array>> {
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  const token = getAuth()?.token ?? null;
  if (token !== null) {
    headers.Authorization = `Bearer ${token}`;
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { method: "GET", headers, signal });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError(0, "network_error", "Cannot reach the server");
  }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null);
    if (response.status === 401 && token !== null) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw toApiError(response.status, payload);
  }
  const type = response.headers.get("Content-Type") ?? "";
  if (response.body === null || !type.startsWith("text/event-stream")) {
    await response.body?.cancel().catch(() => undefined);
    throw new ApiError(response.status, "not_a_stream", "The server did not open a live stream");
  }
  return response.body;
}

/** A file from the API (the log export), with the name the server gave it. */
export interface DownloadedFile {
  blob: Blob;
  filename: string;
}

/** GET a file with the access token; a plain link cannot send the token. */
export async function download(path: string, fallbackName: string): Promise<DownloadedFile> {
  const token = getAuth()?.token ?? null;
  const headers: Record<string, string> = {};
  if (token !== null) {
    headers.Authorization = `Bearer ${token}`;
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { method: "GET", headers });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server");
  }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null);
    if (response.status === 401 && token !== null) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw toApiError(response.status, payload);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  return { blob: await response.blob(), filename: match?.[1] ?? fallbackName };
}

/** Hand a downloaded file to the browser, which saves it like a normal download. */
export function saveFile({ blob, filename }: DownloadedFile): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  // Revoked later: some browsers start reading the file only after click() returns.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
