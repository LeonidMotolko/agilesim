import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiError } from "../services/http";
import { asApiError } from "../utils/errors";

export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  /** True during the first load and after a visible reload, not during silent polling. */
  loading: boolean;
  /** Starts a quiet reload; the promise settles when it has finished (it never rejects). */
  reload: () => Promise<void>;
}

interface Options<T> {
  /** Reload quietly (no loading state) every this many milliseconds. */
  pollMs?: number;
  /**
   * Reload quietly whenever this value changes, e.g. the version of the session (live updates,
   * US-04, US-21). A change while a request is running reloads once that request is done.
   */
  refreshKey?: string | null;
  /**
   * Whether the loaded data already show the current `refreshKey`: the reload is then skipped
   * (several changes in a row need one load, and the answer may be newer than the event).
   */
  isCurrent?: (data: T) => boolean;
}

/**
 * Runs `load` when the component mounts and when `load` changes (wrap it in useCallback), and
 * keeps the loading and error state next to the data so pages need no boilerplate.
 *
 * Polling never cancels a running request (C3): a poll tick or a new `refreshKey` while a
 * request runs waits for it instead of aborting it. Only `reload()`, which follows an action of
 * the user, starts over at once.
 */
export function useAsync<T>(
  load: (signal: AbortSignal) => Promise<T>,
  options: Options<T> = {},
): AsyncState<T> {
  const { pollMs, refreshKey } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const silent = useRef(false);
  const inFlight = useRef(false);
  const pending = useRef(false);
  const latest = useRef<T | null>(null);
  const isCurrent = useRef(options.isCurrent);
  isCurrent.current = options.isCurrent;
  const waiters = useRef<(() => void)[]>([]);

  const settle = useCallback(() => {
    waiters.current.splice(0).forEach((resolve) => resolve());
  }, []);

  /** A quiet reload that does not abort a running request: it follows it instead. */
  const refresh = useCallback(() => {
    if (inFlight.current) {
      pending.current = true;
      return;
    }
    silent.current = true;
    setTick((value) => value + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    if (!silent.current) {
      setLoading(true);
    }
    silent.current = false;
    pending.current = false;
    inFlight.current = true;
    const finish = () => {
      inFlight.current = false;
      setLoading(false);
      settle();
      const upToDate = latest.current !== null && isCurrent.current?.(latest.current) === true;
      if (pending.current && upToDate) {
        pending.current = false;
      } else if (pending.current) {
        pending.current = false;
        silent.current = true;
        setTick((value) => value + 1);
      }
    };
    load(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          latest.current = result;
          setData(result);
          setError(null);
          finish();
        }
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(asApiError(caught));
          finish();
        }
      });
    return () => {
      controller.abort();
      inFlight.current = false;
    };
  }, [load, tick, settle]);

  // Nobody keeps waiting for a reload after the page is gone.
  useEffect(() => settle, [settle]);

  useEffect(() => {
    if (pollMs === undefined) {
      return undefined;
    }
    const timer = window.setInterval(() => {
      // A tick while the last request still runs is skipped, not stacked or aborted (C3).
      if (!inFlight.current) {
        silent.current = true;
        setTick((value) => value + 1);
      }
    }, pollMs);
    return () => window.clearInterval(timer);
  }, [pollMs]);

  const lastKey = useRef(refreshKey);
  useEffect(() => {
    if (lastKey.current === refreshKey) {
      return;
    }
    lastKey.current = refreshKey;
    if (
      !inFlight.current &&
      latest.current !== null &&
      isCurrent.current?.(latest.current) === true
    ) {
      return;
    }
    refresh();
  }, [refreshKey, refresh]);

  const reload = useCallback(() => {
    silent.current = true;
    const finished = new Promise<void>((resolve) => {
      waiters.current.push(resolve);
    });
    setTick((value) => value + 1);
    return finished;
  }, []);

  return { data, error, loading, reload };
}
