import { describe, expect, it } from "vitest";

import type { Template } from "../types/api";
import { templateChanges } from "./templates";

const TEMPLATE: Template = {
  code: "startup-flow",
  name: "Startup Flow",
  kind: "kanban",
  version: 3,
  stages: ["analysis"],
  cards: [
    { number: 1, title: "A", value: 10, is_emergency: false, start_stage: null, work: {} },
    { number: 2, title: "B", value: 20, is_emergency: false, start_stage: null, work: {} },
  ],
  events: [{ code: "e", day: 2, title: "T", description: "D", effect: "none" }],
};

const SAME_CARDS = { 1: { title: "A", value: "10" }, 2: { title: "B", value: "20" } };
const SAME_EVENTS = { e: { title: "T", description: "D" } };

describe("templateChanges", () => {
  it("is null when nothing differs, spaces around the text included", () => {
    const cards = { ...SAME_CARDS, 1: { title: " A ", value: "10.0" } };
    expect(templateChanges(TEMPLATE, "Startup Flow ", cards, SAME_EVENTS)).toBeNull();
  });

  it("lists only the changed name, cards and events, from the loaded version", () => {
    const cards = { ...SAME_CARDS, 2: { title: "B2", value: "25.5" } };
    const events = { e: { title: "T", description: "New text" } };

    expect(templateChanges(TEMPLATE, "Flow 2027", cards, events)).toEqual({
      version: 3,
      name: "Flow 2027",
      cards: [{ number: 2, title: "B2", value: 25.5 }],
      events: [{ code: "e", title: "T", description: "New text" }],
    });
  });
});
