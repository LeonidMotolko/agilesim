"""Accessibility (NFR-07): axe-core finds no serious or critical WCAG 2.2 AA problem.

axe-core is loaded from cdnjs at the start of the run (no new Python or npm dependency) and is
put into the pages as an init script: the pages forbid scripts from other origins (Content
Security Policy), and an init script is added by the browser itself, so the policy stays on.
"""

import urllib.request
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    join_code,
    join_game,
    unique,
)

AXE_URL = "https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.10.2/axe.min.js"
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
BLOCKING = {"serious", "critical"}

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


def with_axe(page: Page, source: str) -> Page:
    """Make axe available on every document the page opens from now on."""
    page.add_init_script(script=source)
    return page


def assert_accessible(page: Page, screen: str) -> None:
    if not page.evaluate("() => typeof window.axe === 'object'"):
        page.reload()  # the document was opened before the init script was added
    violations = page.evaluate(RUN_AXE, WCAG_TAGS)
    blocking = [v for v in violations if v["impact"] in BLOCKING]
    assert blocking == [], f"{screen}: {blocking}"


@pytest.mark.parametrize("path", ["/", "/join", "/login", "/register"])
def test_public_pages_are_accessible(page: Page, axe_source: str, path: str) -> None:
    with_axe(page, axe_source).goto(path)
    expect(page.get_by_role("heading").first).to_be_visible()

    assert_accessible(page, path)


def test_an_empty_form_with_errors_stays_accessible(page: Page, axe_source: str) -> None:
    with_axe(page, axe_source).goto("/login")
    page.get_by_role("button", name="Sign in").click()

    assert_accessible(page, "/login after an empty submit")


def test_the_game_screens_are_accessible(
    page: Page,
    facilitator: Account,
    new_player_page: Callable[[], Page],
    axe_source: str,
) -> None:
    with_axe(page, axe_source).reload()
    expect(page.get_by_role("heading", name="Your sessions")).to_be_visible()
    assert_accessible(page, "sessions")

    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    assert_accessible(page, "session lobby")

    player = with_axe(new_player_page(), axe_source)
    join_game(player, code, team, "Ann")
    assert_accessible(player, "player board before the start")

    page.get_by_role("button", name="Start the game").click()
    expect(page.get_by_role("button", name="Close day 1")).to_be_visible()
    dashboard = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Dashboard", exact=True)
    )
    expect(dashboard.get_by_role("row").filter(has_text=team)).to_be_visible(timeout=SLOW)
    assert_accessible(page, "facilitator dashboard, day 1")

    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)
    player.get_by_role("button", name="Roll the Analysis die").click()
    assert_accessible(player, "player board, day 1 after a roll")
