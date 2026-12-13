import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/*
 * WCAG AA contrast (4.5:1 for normal text) of the colour pairs that the themes define, in both
 * themes (NFR-07). axe cannot judge text on the striped blocked card (it reports text over a
 * background image as "incomplete"), and the e2e audit sees only the states it reaches, so this
 * test is the guard for every pair below.
 */

// Vitest runs from the frontend folder; import.meta.url is not a file: URL under jsdom.
const css = readFileSync(join(process.cwd(), "src/styles.css"), "utf8");

type Palette = Record<string, string>;

function variables(block: string): Palette {
  const found: Palette = {};
  for (const match of block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    const [, name, value] = match;
    if (name !== undefined && value !== undefined) {
      found[name] = value.toLowerCase();
    }
  }
  return found;
}

function themes(): { light: Palette; dark: Palette } {
  const darkStart = css.indexOf("@media (prefers-color-scheme: dark)");
  const lightStart = css.indexOf(":root {");
  const darkEnd = css.indexOf("\n}\n", darkStart);
  if (lightStart < 0 || darkStart < 0 || darkEnd < 0) {
    throw new Error("styles.css no longer has a :root block and a dark-theme block");
  }
  const light = variables(css.slice(lightStart, darkStart));
  return { light, dark: { ...light, ...variables(css.slice(darkStart, darkEnd)) } };
}

/** The colour a rule gives a property: a var(--x) or a hex value. */
function ruleColour(selector: string, property: string, palette: Palette): string {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) {
    throw new Error(`no rule ${selector}`);
  }
  const body = css.slice(start, css.indexOf("}", start));
  const match = new RegExp(`\\n\\s*${property}:\\s*([^;]+);`).exec(body);
  const value = match?.[1]?.trim();
  if (value === undefined) {
    throw new Error(`${selector} has no ${property}`);
  }
  const variable = /^var\(--([\w-]+)\)$/.exec(value)?.[1];
  return resolve(variable === undefined ? value : `--${variable}`, palette);
}

function resolve(colour: string, palette: Palette): string {
  if (colour.startsWith("--")) {
    const value = palette[colour.slice(2)];
    if (value === undefined) {
      throw new Error(`unknown variable ${colour}`);
    }
    return value;
  }
  return colour === "#fff" ? "#ffffff" : colour.toLowerCase();
}

function channels(hex: string): [number, number, number] {
  return [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255) as [
    number,
    number,
    number,
  ];
}

/** color-mix(in srgb, a share, b). */
function mix(a: string, b: string, share: number): string {
  const [x, y] = [channels(a), channels(b)];
  return `#${x
    .map((value, index) =>
      Math.round((value * share + (y[index] ?? 0) * (1 - share)) * 255)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;
}

function luminance(hex: string): number {
  const [r, g, b] = channels(hex).map((value) =>
    value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4,
  ) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (light + 0.05) / (dark + 0.05);
}

/**
 * The text colour of the selected card's cap (feedback of 13 December): white, or dark text on
 * Testing, in the light theme; the dark ink on every stage in the dark theme (its own rule in
 * the dark-theme block after the move buttons).
 */
function capColour(theme: "light" | "dark", stage: string, palette: Palette): string {
  if (theme === "dark") {
    const block = css.slice(css.indexOf("  .card-selected-tag,"));
    const colour = /color:\s*(#[0-9a-fA-F]{6})/.exec(block)?.[1];
    if (colour === undefined) {
      throw new Error("the dark theme no longer sets the colour of .card-selected-tag");
    }
    return resolve(colour, palette);
  }
  const selector = stage === "testing" ? ".stage-testing .card-selected-tag" : ".card-selected-tag";
  return ruleColour(selector, "color", palette);
}

function pairs(palette: Palette, theme: "light" | "dark"): [string, string, string][] {
  const v = (name: string) => resolve(`--${name}`, palette);
  // The blocked card: 12 % --danger over the card surface (styles.css, .card-blocked).
  const stripe = mix(v("danger"), v("surface"), 0.12);
  return [
    ["error banner, timer up, Paused chip", v("danger"), v("danger-bg")],
    ["Blocked badge on a blocked card", v("danger"), stripe],
    ["Ready badge on a blocked card", v("ok"), stripe],
    ["work-left labels on a blocked card", v("muted"), stripe],
    ["Blocked badge on a card", v("danger"), v("surface")],
    ["field error on the page", v("danger"), v("paper")],
    ["Ready badge on a card", v("ok"), v("surface")],
    ["confirm button", ruleColour("button.danger", "color", palette), v("danger")],
    [
      "phase step not reached",
      ruleColour(".phase-steps li", "color", palette),
      ruleColour(".phase-steps li", "background", palette),
    ],
    [
      "current phase",
      ruleColour(".phase-steps li.current", "color", palette),
      ruleColour(".phase-steps li.current", "background", palette),
    ],
    ["muted text on a panel", v("muted"), v("surface")],
    ["muted text on the page", v("muted"), v("paper")],
    // Feedback of 12 December: the In progress / Done heads, the "Entered today" mark and its
    // reason, a finished team, the pressed Accept / Drop of a proposed card, the instructions.
    // A column is 80 % surface over the page (styles.css, .column).
    ["In progress / Done head in a column", v("muted"), mix(v("surface"), v("paper"), 0.8)],
    ["Entered today badge on a card", ruleColour(".badge-entered", "color", palette), v("surface")],
    [
      "Entered today badge on a blocked card",
      ruleColour(".badge-entered", "color", palette),
      stripe,
    ],
    ["wait reason on a card", ruleColour(".card-wait", "color", palette), v("surface")],
    ["wait reason on a blocked card", ruleColour(".card-wait", "color", palette), stripe],
    ["Finished chip of a team", ruleColour(".chip-done", "color", palette), v("surface")],
    [
      "pressed Accept or Drop",
      ruleColour('.proposal button[aria-pressed="true"]', "color", palette),
      ruleColour('.proposal button[aria-pressed="true"]', "background", palette),
    ],
    ["instructions of the day", v("ink"), v("surface-2")],
    ["hint in the card generator", v("muted"), v("surface-2")],
    // Feedback of 13 December: the sidebar, its badges, the game timer and the board's clarity.
    ["section in the sidebar", ruleColour(".sections-link", "color", palette), v("surface")],
    [
      "open section in the sidebar",
      ruleColour('.sections-link[aria-current="page"]', "color", palette),
      ruleColour('.sections-link[aria-current="page"]', "background", palette),
    ],
    [
      "badge of a section",
      ruleColour(".nav-badge", "color", palette),
      ruleColour(".nav-badge", "background", palette),
    ],
    [
      "game timer waiting for the start",
      ruleColour(".game-timer-waiting", "color", palette),
      ruleColour(".game-timer", "background", palette),
    ],
    [
      "game timer when the time is up",
      ruleColour(".game-timer-up", "color", palette),
      ruleColour(".game-timer-up", "background", palette),
    ],
    ["work left on a card", ruleColour(".card-progress-text", "color", palette), v("surface")],
    ["work left on a blocked card", ruleColour(".card-progress-text", "color", palette), stripe],
    ["stage done on a blocked card", v("ok"), stripe],
    ...(["analysis", "development", "testing"] as const).map((stage): [string, string, string] => [
      `Selected cap on a ${stage} card`,
      capColour(theme, stage, palette),
      v(stage),
    ]),
  ];
}

describe("theme colours (WCAG AA, NFR-07)", () => {
  const { light, dark } = themes();

  it("computes the WCAG ratio like the reference values", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
    expect(contrast("#d92d45", "#fde8eb")).toBeCloseTo(4.06, 2);
  });

  for (const [theme, palette] of [
    ["light", light],
    ["dark", dark],
  ] as const) {
    for (const [name, foreground, background] of pairs(palette, theme)) {
      it(`${theme}: ${name} reaches 4.5:1`, () => {
        expect(contrast(foreground, background)).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
});
