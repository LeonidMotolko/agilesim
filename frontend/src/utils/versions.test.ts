import { describe, expect, it } from "vitest";

import { hasTeamPart, newerVersion, sessionPart, teamPart, versionAfterChange } from "./versions";

describe("versions", () => {
  it("never go back, part by part", () => {
    expect(newerVersion(null, "3.7")).toBe("3.7");
    expect(newerVersion("3.9", "4.7")).toBe("4.9");
    expect(newerVersion("3.9", "abc")).toBe("abc"); // an unknown format is taken as it is
  });

  it("take the new number from a change event", () => {
    expect(versionAfterChange("3.7", '{"scope": "team", "id": "t1", "version": 9}')).toBe("3.9");
    expect(versionAfterChange("3.7", '{"scope": "session", "id": "s1", "version": 8}')).toBe("8.7");
  });

  it("ask the server when the event does not say the version", () => {
    expect(versionAfterChange("3.7", '{"scope": "team", "id": "t1"}')).toBeNull();
    expect(versionAfterChange("3.7", "not json")).toBeNull();
    expect(versionAfterChange(null, '{"scope": "team", "version": 9}')).toBeNull();
  });

  it("tell what depends on the session and what on the team", () => {
    expect([sessionPart("3.7"), teamPart("3.7")]).toEqual(["3", "7"]);
    expect([sessionPart(null), teamPart(null)]).toEqual([null, null]);
    expect(hasTeamPart("1.8", "7")).toBe(true);
    expect(hasTeamPart("9.6", "7")).toBe(false);
    expect(hasTeamPart(undefined, "7")).toBe(false);
  });
});
