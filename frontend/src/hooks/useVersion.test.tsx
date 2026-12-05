import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../services/http";
import type { Version } from "../types/api";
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
    expect(result.current).toEqual({ version: null, error: null });
  });
});
