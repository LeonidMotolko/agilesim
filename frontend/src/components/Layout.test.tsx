import { describe, expect, it } from "vitest";

import { pageTitle } from "./Layout";

describe("pageTitle", () => {
  it("names each route and falls back to not found", () => {
    expect(pageTitle("/")).toBe("AgileSim");
    expect(pageTitle("/play")).toBe("Your game – AgileSim");
    expect(pageTitle("/sessions/")).toBe("Your sessions – AgileSim");
    expect(pageTitle("/sessions/0b5c")).toBe("Session – AgileSim");
    expect(pageTitle("/nowhere")).toBe("Page not found – AgileSim");
  });
});
