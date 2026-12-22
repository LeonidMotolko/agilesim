import { useEffect, useMemo, useState } from "react";

import { LIVE_RECONNECT_MS, LIVE_STALL_MS, LIVE_VERSION_POLL_MS } from "../constants";
import { ApiError } from "../services/http";
import { readEvents, type SseEvent } from "../services/sse";
import type { Version } from "../types/api";
import { asApiError } from "../utils/errors";
import { newerVersion } from "../utils/versions";

/**
 * The live stream of a page: "off" without one, "connecting" until it first answers, "live"
 * while the server pushes the changes, "reconnecting" while it is down and the version is
 * polled every second instead.
 */
export type LiveStatus = "off" | "connecting" | "live" | "reconnecting";

export interface VersionState {
  /** The last version the server gave, null before the first answer. */
  version: string | null;
  /** The error of the last check, null after a good answer. */
  error: ApiError | null;
  /** The state of the live stream, for the indicator in the status bar. */
  live: LiveStatus;
}

/** Opens the page's stream of Server-Sent Events (e.g. `api.sessionLive`). */
export type OpenLiveStream = (signal: AbortSignal) => Promise<ReadableStream<Uint8Array>>;

export interface VersionOptions {
  /**
   * The live stream (Server-Sent Events). Wrap it in useCallback: a new function opens a new
   * stream. Without it the version is only polled every `intervalMs`.
   */
  stream?: OpenLiveStream | null;
  /** How often the version is still asked for while the stream is connected (safety net). */
  liveIntervalMs?: number;
  /**
   * The version after a "change" event, from the number the event carries, or null when it has to
   * be asked for. Without it every event asks the server. Pass a function that never changes.
   */
  afterChange?: (current: string | null, data: string) => string | null;
}

/** The events after which the version is checked at once; any other event is ignored. */
const CHECK_EVENTS = new Set(["ready", "change", "resync"]);

/** Resolves after `ms`, or at once when `signal` aborts. */
function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    let timer = 0;
    const done = () => {
      window.clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    if (signal.aborted) {
      resolve();
      return;
    }
    timer = window.setTimeout(done, ms);
    signal.addEventListener("abort", done);
  });
}

/**
 * Keeps a small version string of the page's data up to date (US-04, US-21: changes appear
 * within 2 s). Pages pass the version to useAsync as `refreshKey`, so the data is fetched again
 * only when something changed. `load` null switches everything off.
 *
 * With `stream`, the page opens ONE stream of Server-Sent Events: the server pushes "change"
 * (and "resync" after it dropped events), and each of them, and the "ready" of a new stream,
 * triggers a version check at once. While the stream is connected the version is also asked
 * for every `liveIntervalMs` (15 s), in case a change got lost; while it is not (an error, a
 * proxy that buffers, an old browser), it is asked for every `intervalMs` (1 s) as before, and
 * the stream is opened again after 1, 2, 5, 10, then every 30 s. The stream counts as connected
 * only after its "ready" event arrives, so a proxy that holds the events back is noticed. It is
 * aborted when the page unmounts (also on sign-out, which leaves the page), and not opened again
 * after a 401.
 *
 * A periodic check while the last one still runs is skipped, never aborted (C3). A check asked
 * for by the stream while one runs is made again once it is done, because the running one may
 * have read the version just before the change was committed.
 */
export function useVersion(
  load: ((signal: AbortSignal) => Promise<Version>) | null,
  intervalMs: number,
  options: VersionOptions = {},
): VersionState {
  const stream = options.stream ?? null;
  const afterChange = options.afterChange ?? null;
  const liveIntervalMs = options.liveIntervalMs ?? LIVE_VERSION_POLL_MS;
  const [state, setState] = useState<{ version: string | null; error: ApiError | null }>({
    version: null,
    error: null,
  });
  const [live, setLive] = useState<LiveStatus>("connecting");

  useEffect(() => {
    if (load === null) {
      return undefined;
    }
    const controller = new AbortController();
    const { signal } = controller;
    let known: string | null = null;
    const learn = (version: string) => {
      known = newerVersion(known, version);
      const next = known;
      setState((current) =>
        current.version === next && current.error === null
          ? current
          : { version: next, error: null },
      );
    };
    let running = false;
    let again = false;
    const check = (urgent = false) => {
      if (running) {
        again = again || urgent;
        return;
      }
      running = true;
      load(signal)
        .then((result) => {
          if (!signal.aborted) {
            learn(result.version);
          }
        })
        .catch((caught: unknown) => {
          if (!signal.aborted) {
            const error = asApiError(caught);
            setState((current) =>
              current.error?.status === error.status
                ? current
                : { version: current.version, error },
            );
          }
        })
        .finally(() => {
          running = false;
          if (again && !signal.aborted) {
            again = false;
            check();
          }
        });
    };

    let timer = 0;
    let period = 0;
    // Switches between polling every second and the slow safety net; the same period again
    // (another failed reconnect) keeps the running interval and its rhythm.
    const pollEvery = (ms: number) => {
      if (ms === period) {
        return;
      }
      period = ms;
      window.clearInterval(timer);
      timer = window.setInterval(() => check(), ms);
    };

    check();
    pollEvery(intervalMs);

    const follow = async (open: OpenLiveStream) => {
      setLive("connecting");
      let failures = 0;
      while (!signal.aborted) {
        const connection = new AbortController();
        const drop = () => connection.abort();
        signal.addEventListener("abort", drop);
        let stall = 0;
        const watch = () => {
          window.clearTimeout(stall);
          stall = window.setTimeout(drop, LIVE_STALL_MS);
        };
        let connected = false;
        let refused = false;
        const onEvent = (event: SseEvent) => {
          if (event.type === "ready") {
            connected = true;
            failures = 0;
            setLive("live");
            pollEvery(liveIntervalMs);
          }
          if (CHECK_EVENTS.has(event.type)) {
            // The event itself says the new version, which saves a request per page and change.
            const next =
              event.type === "change" ? (afterChange?.(known, event.data) ?? null) : null;
            if (next !== null) {
              learn(next);
            } else {
              check(true);
            }
          }
        };
        try {
          watch();
          const body = await open(connection.signal);
          watch();
          await readEvents(body, connection.signal, onEvent, watch);
        } catch (caught) {
          // A 401 means the sign-in is gone (the app signs out); anything else is retried.
          refused = caught instanceof ApiError && caught.status === 401;
        } finally {
          window.clearTimeout(stall);
          signal.removeEventListener("abort", drop);
          connection.abort();
        }
        if (signal.aborted) {
          return;
        }
        // The stream is down (or ended after its 30 minutes): poll every second until it is
        // back, and look at once for what may have changed since its last event.
        setLive("reconnecting");
        pollEvery(intervalMs);
        if (connected) {
          check(true);
        }
        if (refused) {
          return;
        }
        const delay =
          LIVE_RECONNECT_MS[Math.min(failures, LIVE_RECONNECT_MS.length - 1)] ?? intervalMs;
        failures += 1;
        await wait(delay, signal);
      }
    };
    if (stream !== null) {
      void follow(stream);
    }

    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [load, intervalMs, stream, liveIntervalMs, afterChange]);

  const status: LiveStatus = load === null || stream === null ? "off" : live;
  // The same object until something changes, like the state it is made of.
  return useMemo(
    () => ({ version: state.version, error: state.error, live: status }),
    [state, status],
  );
}
