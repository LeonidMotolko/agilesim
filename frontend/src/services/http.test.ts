import { afterEach, describe, expect, it, vi } from "vitest";

import { setAuth } from "./authStorage";
import { ApiError, UNAUTHORIZED_EVENT, download, openStream, request } from "./http";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("request", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAuth(null);
  });

  it("returns the parsed body and calls the versioned API path", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ status: "ok" }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await request<{ status: string }>("GET", "/sessions");

    expect(result).toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/sessions",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("sends the access token and a JSON body", async () => {
    setAuth({ token: "secret", role: "facilitator", participant: null, rejoinToken: null });
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}));
    vi.stubGlobal("fetch", fetchMock);

    await request("POST", "/sessions", { body: { name: "Group 1" } });

    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.headers).toMatchObject({
      Authorization: "Bearer secret",
      "Content-Type": "application/json",
    });
    expect(init.body).toBe('{"name":"Group 1"}');
  });

  it("turns the uniform error body into an ApiError", async () => {
    const body = { error: { code: "rule_violation", message: "Card blocked" } };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(body, 422)));

    const failure = request("POST", "/teams/1/spend").catch((error: unknown) => error);

    await expect(failure).resolves.toMatchObject({
      status: 422,
      code: "rule_violation",
      message: "Card blocked",
    });
    expect(await failure).toBeInstanceOf(ApiError);
  });

  it("reports an unreachable server as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    await expect(request("GET", "/sessions")).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });

  it("announces a rejected token so the app can sign out", async () => {
    setAuth({ token: "old", role: "facilitator", participant: null, rejoinToken: null });
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(jsonResponse({ error: { code: "unauthorized", message: "x" } }, 401)),
    );
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);

    await expect(request("GET", "/sessions")).rejects.toMatchObject({ status: 401 });

    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });

  it("does not announce a 401 of a request that sent no token (wrong password)", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(jsonResponse({ error: { code: "unauthorized", message: "Bad" } }, 401)),
    );
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);

    await expect(request("POST", "/auth/login", { auth: false })).rejects.toBeInstanceOf(ApiError);

    expect(listener).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });
});

describe("download", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAuth(null);
  });

  it("sends the access token and keeps the file name of the server", async () => {
    setAuth({ token: "secret", role: "facilitator", participant: null, rejoinToken: null });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response("team,day\r\n", {
        status: 200,
        headers: {
          "Content-Type": "text/csv",
          "Content-Disposition": 'attachment; filename="Group_1_ABC123_log.csv"',
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = await download("/sessions/s1/export.csv", "log.csv");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/sessions/s1/export.csv",
      expect.objectContaining({ headers: { Authorization: "Bearer secret" } }),
    );
    expect(file.filename).toBe("Group_1_ABC123_log.csv");
    expect(await file.blob.text()).toBe("team,day\r\n");
  });

  it("uses the fallback name and turns an error answer into an ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response("x", { status: 200 }))
        .mockResolvedValueOnce(
          jsonResponse({ error: { code: "forbidden", message: "Not yours" } }, 403),
        ),
    );

    expect((await download("/a", "log.csv")).filename).toBe("log.csv");
    await expect(download("/b", "log.csv")).rejects.toMatchObject({
      status: 403,
      message: "Not yours",
    });
  });
});

describe("openStream", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAuth(null);
  });

  it("sends the token in the header, never in the address, and returns the body", async () => {
    setAuth({ token: "secret", role: "participant", participant: null, rejoinToken: null });
    const body = new ReadableStream<Uint8Array>();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(body, {
        status: 200,
        headers: { "Content-Type": "text/event-stream; charset=utf-8" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();

    const stream = await openStream("/sessions/s1/live", controller.signal);

    expect(typeof stream.getReader).toBe("function");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/sessions/s1/live");
    expect(url).not.toContain("secret");
    expect(init).toMatchObject({
      method: "GET",
      headers: { Accept: "text/event-stream", Authorization: "Bearer secret" },
      signal: controller.signal,
    });
  });

  it("refuses an answer that is not an event stream, e.g. a proxy's page", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response("<html></html>", { status: 200, headers: { "Content-Type": "text/html" } }),
        ),
    );

    await expect(
      openStream("/sessions/s1/live", new AbortController().signal),
    ).rejects.toMatchObject({ code: "not_a_stream" });
  });

  it("turns an error answer into an ApiError and announces a rejected token", async () => {
    setAuth({ token: "old", role: "participant", participant: null, rejoinToken: null });
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse({ error: { code: "unauthorized", message: "x" } }, 401))
        .mockResolvedValueOnce(jsonResponse({ error: { code: "forbidden", message: "No" } }, 403))
        .mockRejectedValueOnce(new TypeError("Failed to fetch")),
    );
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    const signal = new AbortController().signal;

    await expect(openStream("/sessions/s1/live", signal)).rejects.toMatchObject({ status: 401 });
    await expect(openStream("/sessions/s1/live", signal)).rejects.toMatchObject({
      status: 403,
      message: "No",
    });
    await expect(openStream("/sessions/s1/live", signal)).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });
});
