"""Accessibility (NFR-07): axe-core finds no serious or critical WCAG 2.2 AA problem.

axe-core is loaded from cdnjs at the start of the run (no new Python or npm dependency) and is
put into the pages as an init script: the pages forbid scripts from other origins (Content
Security Policy), and an init script is added by the browser itself, so the policy stays on.

The app follows the system theme (``prefers-color-scheme`` in styles.css), so every screen is
audited in the light and in the dark theme, and the audits include the states with the
strongest colours: an error banner, a rolled die, the selected card and a paused game. Since
the sidebar of 13 December a session page shows one section at a time, so every main section
of the facilitator's page (in the lobby and during the game) and of the player's page (before
the start and after a roll) is opened from the sidebar and audited, with its badges and the
status bar. The panels of the feedback of 12 December are audited too: the lobby's card list
with the AI's proposals, the question before a day is forced closed, the events library and
"Add a card", and the player's captain vote and close-day conditions. Text on the striped
blocked card is out of axe's reach (it reports text over a background image as "incomplete");
the colour pairs of both themes are checked by frontend/src/styles.contrast.test.ts.
"""

import re
import urllib.request
from collections.abc import Callable
from typing import Literal

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    join_code,
    join_game,
    open_section,
    unique,
    vote_captain,
)

AXE_URL = "https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.10.2/axe.min.js"
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
BLOCKING = {"serious", "critical"}
ColorScheme = Literal["light", "dark"]
COLOR_SCHEMES: list[ColorScheme] = ["light", "dark"]
# The sidebars of a Startup Flow session (frontend/src/pages/SessionPage.tsx, PlayPage.tsx).
FACILITATOR_SECTIONS = (
    "Overview",
    "Teams",
    "Boards",
    "Dashboard",
    "Events",
    "Retrospective",
    "Cards",
    "Assistant",
    "Results",
    "Participants",
    "Settings",
)
PLAYER_SECTIONS = ("Board", "Team", "Feedback", "Survey", "Help")

RUN_AXE = """async (tags) => {
  const result = await window.axe.run(document, { runOnly: { type: "tag", values: tags } });
  return result.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.slice(0, 3).map((n) => n.target.join(" ")),
  }));
}"""


@pytest.fixture(scope="session")
def axe_source() -> str:
    with urllib.request.urlopen(AXE_URL, timeout=60) as response:
        return response.read().decode("utf-8")


def with_axe(page: Page, source: str, color_scheme: ColorScheme = "light") -> Page:
    """Make axe available on every document the page opens from now on, in the given theme.

    Reduced motion makes the app's animations end at once (styles.css), so axe judges the
    settled screen and not a toast or a die that is still fading in.
    """
    page.emulate_media(color_scheme=color_scheme, reduced_motion="reduce")
    page.add_init_script(script=source)
    return page


def assert_accessible(page: Page, screen: str) -> None:
    if not page.evaluate("() => typeof window.axe === 'object'"):
        page.reload()  # the document was opened before the init script was added
    violations = page.evaluate(RUN_AXE, WCAG_TAGS)
    blocking = [v for v in violations if v["impact"] in BLOCKING]
    assert blocking == [], f"{screen}: {blocking}"


def audit_sections(page: Page, sections: tuple[str, ...], screen: str) -> None:
    """Open every section from the sidebar and audit it once its heading is there."""
    for name in sections:
        open_section(page, name)
        expect(page.locator(".sections-main").get_by_role("heading").first).to_be_visible()
        assert_accessible(page, f"{screen}, {name}")


@pytest.mark.parametrize("color_scheme", COLOR_SCHEMES)
@pytest.mark.parametrize("path", ["/", "/join", "/login", "/register"])
def test_public_pages_are_accessible(
    page: Page, axe_source: str, path: str, color_scheme: ColorScheme
) -> None:
    with_axe(page, axe_source, color_scheme).goto(path)
    expect(page.get_by_role("heading").first).to_be_visible()

    assert_accessible(page, f"{path} ({color_scheme})")


@pytest.mark.parametrize("color_scheme", COLOR_SCHEMES)
def test_an_empty_form_with_errors_stays_accessible(
    page: Page, axe_source: str, color_scheme: ColorScheme
) -> None:
    with_axe(page, axe_source, color_scheme).goto("/login")
    page.get_by_role("button", name="Sign in").click()

    assert_accessible(page, f"/login after an empty submit ({color_scheme})")


@pytest.mark.parametrize("color_scheme", COLOR_SCHEMES)
def test_an_error_banner_stays_accessible(
    page: Page, axe_source: str, color_scheme: ColorScheme
) -> None:
    # A wrong join code: the server answers 404 and the join page shows an ErrorBanner.
    with_axe(page, axe_source, color_scheme).goto("/join")
    page.get_by_label("Join code", exact=True).fill("ZZZZZZ")
    page.get_by_role("button", name="Find my game").click()
    expect(page.get_by_role("alert")).to_contain_text("No game has this code")

    assert_accessible(page, f"/join with a wrong code ({color_scheme})")


@pytest.mark.parametrize("color_scheme", COLOR_SCHEMES)
def test_the_game_screens_are_accessible(
    page: Page,
    facilitator: Account,
    new_player_page: Callable[[], Page],
    axe_source: str,
    color_scheme: ColorScheme,
) -> None:
    theme = f" ({color_scheme})"
    with_axe(page, axe_source, color_scheme).reload()
    expect(page.get_by_role("heading", name="Your sessions")).to_be_visible()
    assert_accessible(page, "sessions" + theme)

    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    audit_sections(page, FACILITATOR_SECTIONS, "session lobby" + theme)

    # The lobby's card list with the AI's proposals (the template set without an AI key).
    open_section(page, "Cards")
    cards = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Cards", exact=True)
    )
    cards.get_by_role("button", name="Generate with AI").click()
    generator = cards.get_by_role("region", name="Generate cards with AI")
    generator.get_by_label("What cards do you want?").fill("Cards for a fintech startup")
    generator.get_by_label("Number of cards").fill("2")
    generator.get_by_role("button", name="Generate", exact=True).click()
    expect(generator.get_by_role("button", name="Add accepted cards (0)")).to_be_visible(
        timeout=SLOW
    )
    generator.get_by_role("button", name=re.compile(r"^Accept card 1, ")).click()
    assert_accessible(page, "session lobby, proposed cards" + theme)
    generator.get_by_role("button", name="Close", exact=True).click()

    player = with_axe(new_player_page(), axe_source, color_scheme)
    join_game(player, code, team, "Ann")
    audit_sections(player, PLAYER_SECTIONS, "player before the start" + theme)

    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    open_section(page, "Teams")
    expect(page.get_by_role("button", name=f"Close day 1 for {team}")).to_be_visible()
    open_section(page, "Dashboard")
    dashboard = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Dashboard", exact=True)
    )
    expect(dashboard.get_by_role("row").filter(has_text=team)).to_be_visible(timeout=SLOW)
    open_section(page, "Events")
    page.get_by_text("Ready-made events (5)").click()
    expect(page.get_by_role("button", name="Trigger Marketing push")).to_be_visible()
    assert_accessible(page, "facilitator, day 1, ready-made events" + theme)
    # Every section during the game: the teams panel, the board viewer, the events library
    # with its team picker, "Add a card", the results and the settings with the exports.
    audit_sections(page, FACILITATOR_SECTIONS, "facilitator, day 1" + theme)

    # The question before a day is forced closed (nobody rolled yet), then cancelled.
    open_section(page, "Teams")
    page.get_by_role("button", name=f"Close day 1 for {team}").click()
    check = page.get_by_role("region", name=f"Before closing day 1 of {team}")
    expect(check).to_be_visible()
    assert_accessible(page, "facilitator, force close question" + theme)
    check.get_by_role("button", name="Cancel").click()

    # The player's team day: the captain vote and, for the captain, the close-day conditions.
    vote_captain(player, "Ann")
    expect(player.get_by_role("button", name="Close day 1")).to_be_disabled(timeout=SLOW)
    expect(player.get_by_role("list", name="Before the day can be closed:")).to_be_visible()
    assert_accessible(player, "player, captain before closing" + theme)

    open_section(player, "Board")
    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)
    player.get_by_role("button", name="Roll the Analysis die").click()
    # The audit waits for the result: the face replaces the button once the board has reloaded.
    expect(player.get_by_role("img", name=re.compile(r"^Analysis die shows \d$"))).to_be_visible(
        timeout=SLOW
    )
    # The selected card: its stage-coloured cap and the spend panel naming what it needs.
    analysis.locator("li.card").first.get_by_role("button", name="Work on it").click()
    expect(analysis.locator("li.card-selected")).to_contain_text("Selected")
    expect(
        player.get_by_text(re.compile(r"^ID-\d+ needs \d+ Analysis points?; you have \d$"))
    ).to_be_visible()
    audit_sections(player, PLAYER_SECTIONS, "player, day 1 after a roll" + theme)

    # A paused game: the "Paused" chip on the facilitator's page and the banner on the board.
    open_section(page, "Overview")
    page.get_by_role("button", name="Pause the game").click()
    expect(page.locator(".chip-paused")).to_be_visible()
    assert_accessible(page, "facilitator, game paused" + theme)
    paused = player.get_by_role("status").filter(has_text="Game paused.")
    expect(paused).to_be_visible(timeout=SLOW)
    assert_accessible(player, "player, game paused" + theme)
