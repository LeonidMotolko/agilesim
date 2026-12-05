import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useAsync } from "./useAsync";

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

describe("useAsync", () => {
  it("resolves reload() only after the new data has arrived", async () => {
    let value = 1;
    const load = vi.fn(() => Promise.resolve(value));
    const { result } = renderHook(() => useAsync(load));
    await waitFor(() => expect(result.current.data).toBe(1));

    value = 2;
    let finished: Promise<void> = Promise.resolve();
    // Not awaited inside act: the reload needs a render, which act only flushes when it ends.
    act(() => {
      finished = result.current.reload();
    });
    await finished;

    expect(load).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(result.current.data).toBe(2));
  });

  it("neither aborts nor repeats a request that still runs when the poll ticks (C3)", async () => {
    let resolve: (value: number) => void = () => undefined;
    const signals: AbortSignal[] = [];
    const load = vi.fn((signal: AbortSignal) => {
      signals.push(signal);
      return new Promise<number>((done) => {
        resolve = done;
      });
    });
    const { result } = renderHook(() => useAsync(load, { pollMs: 20 }));

    await pause(120);
    expect(load).toHaveBeenCalledTimes(1);
    expect(signals[0]?.aborted).toBe(false);

    act(() => resolve(7));
    await waitFor(() => expect(result.current.data).toBe(7));
  });

  it("loads again when the refresh key (the live version) changes", async () => {
    let value = 1;
    const load = vi.fn(() => Promise.resolve(value));
    const { result, rerender } = renderHook(
      ({ version }: { version: string | null }) => useAsync(load, { refreshKey: version }),
      { initialProps: { version: "1.0" } },
    );
    await waitFor(() => expect(result.current.data).toBe(1));

    value = 2;
    rerender({ version: "1.1" });

    await waitFor(() => expect(result.current.data).toBe(2));
    rerender({ version: "1.1" });
    expect(load).toHaveBeenCalledTimes(2);
  });
});
