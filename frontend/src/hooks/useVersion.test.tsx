import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LIVE_STALL_MS } from "../constants";
import { setAuth } from "../services/authStorage";
import { ApiError, openStream } from "../services/http";
import type { Version } from "../types/api";
import { versionAfterChange } from "../utils/versions";
import { useVersion } from "./useVersion";

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

describe("useVersion", () => {
  it("asks again on every interval and reports the newest version", async () => {
    const load = vi
      .fn<(signal: AbortSignal) => Promise<Version>>()
      .mockResolvedValueOnce({ version: "3.1" })
      .mockResolvedValue({ version: "3.2" });
    const { result } = renderHook(() => useVersion(load, 20));

    await waitFor(() => expect(result.current.version).toBe("3.2"));
    expect(result.current.error).toBeNull();
    expect(result.current.live).toBe("off");
  });

  it("skips a check while the last one still runs", async () => {
    const load = vi
      .fn<(signal: AbortSignal) => Promise<Version>>()
      .mockReturnValue(new Promise<Version>(() => undefined));
    renderHook(() => useVersion(load, 20));

    await pause(120);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("keeps the error, so a player moved to another team can be noticed (M1)", async () => {
    const load = vi
      .fn<(signal: AbortSignal) => Promise<Version>>()
      .mockRejectedValue(new ApiError(403, "forbidden", "You are not a player of this team"));
    const { result } = renderHook(() => useVersion(load, 1000));

    await waitFor(() => expect(result.current.error?.status).toBe(403));
    expect(result.current.version).toBeNull();
  });

  it("does nothing without a loader", async () => {
    const { result } = renderHook(() => useVersion(null, 20));

    await pause(50);
    expect(result.current).toEqual({ version: null, error: null, live: "off" });
  });
});

// ---- the live stream (Server-Sent Events), with fake timers and a fetch that streams ----

const READY = 'event: ready\ndata: {"session_id": "s1", "retry_ms": 3000}\n\n';
const CHANGE = 'event: change\ndata: {"scope": "team", "id": "t1"}\n\n';

/** A stream the test writes to as the server would; `cancel` tells that the client closed it. */
function serverStream() {
  const encoder = new TextEncoder();
  const cancel = vi.fn();
  let controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  const body = new ReadableStream<Uint8Array>({
    start(started) {
      controller = started;
    },
    cancel,
  });
  return {
    body,
    cancel,
    send: (text: string) => controller?.enqueue(encoder.encode(text)),
    end: () => controller?.close(),
  };
}

function streamResponse(body: ReadableStream<Uint8Array>): Response {
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream; charset=utf-8" },
  });
}

/** The page's stream, opened through the real HTTP client (fetch is the test's). */
const openLive = (signal: AbortSignal) => openStream("/sessions/s1/live", signal);

/** Lets the promises of the hook settle (fetch, the reads of the stream, the checks). */
async function settle(): Promise<void> {
  for (let round = 0; round < 3; round += 1) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
  }
}

/** Moves the fake clock on, firing the timers that fall due, and lets everything settle. */
async function advance(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
  await settle();
}

function versions(...values: string[]) {
  const load = vi.fn<(signal: AbortSignal) => Promise<Version>>();
  for (const version of values) {
    load.mockResolvedValueOnce({ version });
  }
  return load.mockResolvedValue({ version: values[values.length - 1] ?? "1" });
}

describe("useVersion with the live stream", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    setAuth({ token: "secret", role: "participant", participant: null, rejoinToken: null });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    setAuth(null);
  });

  it("takes the version from the event itself, without asking the server", async () => {
    const server = serverStream();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamResponse(server.body)));
    const load = vi
      .fn<(signal: AbortSignal) => Promise<Version>>()
      .mockResolvedValue({ version: "3.7" });
    const { result } = renderHook(() =>
      useVersion(load, 1000, { stream: openLive, afterChange: versionAfterChange }),
    );
    await settle();
    server.send(READY);
    await settle();
    const asked = load.mock.calls.length;

    server.send('event: change\ndata: {"scope": "team", "id": "t1", "version": 9}\n\n');
    await settle();

    expect(result.current.version).toBe("3.9");
    expect(load).toHaveBeenCalledTimes(asked);
    // An older answer never takes the page back.
    server.send(CHANGE);
    await settle();
    expect(load).toHaveBeenCalledTimes(asked + 1);
    expect(result.current.version).toBe("3.9");
  });

  it("checks at once when the stream is ready, then only every 15 s while it is connected", async () => {
    const server = serverStream();
    const fetchMock = vi.fn().mockResolvedValue(streamResponse(server.body));
    vi.stubGlobal("fetch", fetchMock);
    const load = versions("1");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    await settle();
    expect(load).toHaveBeenCalledTimes(1);
    expect(result.current.live).toBe("connecting");

    server.send(READY);
    await settle();
    expect(result.current.live).toBe("live");
    expect(load).toHaveBeenCalledTimes(2);

    // No more polling every second: the next check is the safety net after 15 s.
    await advance(14_999);
    expect(load).toHaveBeenCalledTimes(2);
    await advance(1);
    expect(load).toHaveBeenCalledTimes(3);
    // One stream for the page, with the token in the header and not in the address.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/sessions/s1/live");
    expect(init.headers).toMatchObject({
      Accept: "text/event-stream",
      Authorization: "Bearer secret",
    });
  });

  it("checks the version at once on a change and on a resync, but not on a ping", async () => {
    const server = serverStream();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamResponse(server.body)));
    const load = versions("1", "1", "2", "3");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    server.send(READY);
    await settle();
    expect(result.current.version).toBe("1");

    server.send(CHANGE);
    await settle();
    expect(load).toHaveBeenCalledTimes(3);
    expect(result.current.version).toBe("2");

    server.send(": ping\n\n");
    await settle();
    expect(load).toHaveBeenCalledTimes(3);

    server.send("event: resync\ndata: {}\n\n");
    await settle();
    expect(load).toHaveBeenCalledTimes(4);
    expect(result.current.version).toBe("3");
  });

  it("checks again after a running check when a change arrives meanwhile", async () => {
    const server = serverStream();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamResponse(server.body)));
    let release: (version: Version) => void = () => undefined;
    const load = vi
      .fn<(signal: AbortSignal) => Promise<Version>>()
      .mockReturnValueOnce(
        new Promise<Version>((resolve) => {
          release = resolve;
        }),
      )
      .mockResolvedValue({ version: "2" });
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    await settle();

    // The first check still runs when the stream announces a change: it is not aborted...
    server.send(READY);
    server.send(CHANGE);
    await settle();
    expect(load).toHaveBeenCalledTimes(1);

    // ...and once it is done (it may have read the version before the change), one more.
    await act(async () => {
      release({ version: "1" });
    });
    await settle();
    expect(load).toHaveBeenCalledTimes(2);
    expect(result.current.version).toBe("2");
  });

  it("polls every second while the stream fails and opens it again after 1, 2 and 5 s", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);
    const load = versions("1");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.live).toBe("reconnecting");

    await advance(999);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await advance(1_999);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    await advance(4_999);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    // The version was asked for about every second meanwhile (8 s).
    expect(load.mock.calls.length).toBeGreaterThanOrEqual(8);

    // The server is back: the stream is live again and the polling slows down.
    const server = serverStream();
    fetchMock.mockResolvedValueOnce(streamResponse(server.body));
    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(4);
    server.send(READY);
    await settle();
    expect(result.current.live).toBe("live");
    const checks = load.mock.calls.length;
    await advance(10_000);
    expect(load).toHaveBeenCalledTimes(checks);
  });

  it("falls back to polling when the stream ends, checks at once and reconnects", async () => {
    const first = serverStream();
    const second = serverStream();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(streamResponse(first.body))
      .mockResolvedValueOnce(streamResponse(second.body));
    vi.stubGlobal("fetch", fetchMock);
    const load = versions("1");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    first.send(READY);
    await settle();
    expect(load).toHaveBeenCalledTimes(2);

    // The server ends the stream (after its 30 minutes, or a restart).
    first.end();
    await settle();
    expect(result.current.live).toBe("reconnecting");
    expect(load).toHaveBeenCalledTimes(3);

    await advance(1_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    second.send(READY);
    await settle();
    expect(result.current.live).toBe("live");
  });

  it("drops a stream that stays silent and opens a new one", async () => {
    // The stream is handed over directly (no fetch Response around it): cancelling a fetch
    // body does not settle under fake timers, while a plain ReadableStream does.
    const first = serverStream();
    const open = vi
      .fn<(signal: AbortSignal) => Promise<ReadableStream<Uint8Array>>>()
      .mockResolvedValueOnce(first.body)
      .mockImplementation(() => Promise.resolve(serverStream().body));
    // The loader is made once: a new one on every render would restart the effect and the stream.
    const load = versions("1");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: open }));
    await settle();
    first.send(READY);
    await settle();
    expect(result.current.live).toBe("live");

    // Silence for 45 s: the stream is given up and opened again a second later.
    await advance(LIVE_STALL_MS);
    expect(first.cancel).toHaveBeenCalled();
    expect(result.current.live).toBe("reconnecting");
    expect(open).toHaveBeenCalledTimes(1);
    await advance(1_000);
    expect(open).toHaveBeenCalledTimes(2);
  });

  it("closes the stream and stops checking when the page unmounts", async () => {
    const server = serverStream();
    const fetchMock = vi.fn().mockResolvedValue(streamResponse(server.body));
    vi.stubGlobal("fetch", fetchMock);
    const load = versions("1");
    const { unmount } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    server.send(READY);
    await settle();
    const checks = load.mock.calls.length;

    unmount();
    await settle();
    expect(server.cancel).toHaveBeenCalled();
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.signal?.aborted).toBe(true);

    await advance(60_000);
    expect(load).toHaveBeenCalledTimes(checks);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not open the stream again after a 401, and keeps polling every second", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: { code: "unauthorized", message: "x" } }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const load = versions("1");
    const { result } = renderHook(() => useVersion(load, 1000, { stream: openLive }));
    await settle();
    expect(result.current.live).toBe("reconnecting");

    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(load.mock.calls.length).toBeGreaterThanOrEqual(60);
  });
});
