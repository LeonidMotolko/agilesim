import { useEffect, useState } from "react";

import type { ApiError } from "../services/http";
import type { Version } from "../types/api";
import { asApiError } from "../utils/errors";

export interface VersionState {
  /** The last version the server gave, null before the first answer. */
  version: string | null;
  /** The error of the last check, null after a good answer. */
  error: ApiError | null;
}

/**
 * Asks the server every `intervalMs` for a small version string of the page's data (US-04,
 * US-21: changes appear within 2 s). Pages pass the version to useAsync as `refreshKey`, so the
 * data is fetched again only when something changed. A check while the last one still runs is
 * skipped, never aborted (C3). `load` null switches the checks off.
 */
export function useVersion(
  load: ((signal: AbortSignal) => Promise<Version>) | null,
  intervalMs: number,
): VersionState {
  const [state, setState] = useState<VersionState>({ version: null, error: null });

  useEffect(() => {
    if (load === null) {
      return undefined;
    }
    const controller = new AbortController();
    let running = false;
    const check = () => {
      if (running) {
        return;
      }
      running = true;
      load(controller.signal)
        .then((result) => {
          if (!controller.signal.aborted) {
            setState((current) =>
              current.version === result.version && current.error === null
                ? current
                : { version: result.version, error: null },
            );
          }
        })
        .catch((caught: unknown) => {
          if (!controller.signal.aborted) {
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
        });
    };
    check();
    const timer = window.setInterval(check, intervalMs);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [load, intervalMs]);

  return state;
}
