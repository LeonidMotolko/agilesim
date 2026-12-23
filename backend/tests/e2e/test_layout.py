"""The layout on a phone, a tablet, a laptop and a projector (feedback of 23 December).

The names are the longest the server accepts, one of them a single word, because those broke the
old layout: no page may scroll sideways, and what a player needs next has to be in the window.
"""

from collections.abc import Callable

from playwright.sync_api import Page, ViewportSize, expect

from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    join_code,
    join_game,
    open_section,
    unique,
)
from tests.e2e.test_accessibility import FACILITATOR_SECTIONS, PLAYER_SECTIONS

SIZES = ((320, 568), (390, 844), (768, 1024), (1280, 720), (1920, 1080))
PHONE: ViewportSize = {"width": 390, "height": 844}
LAPTOP: ViewportSize = {"width": 1280, "height": 720}


def assert_no_sideways_scroll(page: Page, where: str) -> None:
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        extra = page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert extra <= 0, f"{where} is {extra} px too wide at {width} px"
    page.set_viewport_size(LAPTOP)


def test_no_page_scrolls_sideways_and_the_board_fits(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Donaudampfschifffahrtselektrizitatenhauptbetriebswerk")[-60:]
    create_session(page, unique("Introduction to Kanban for the second year group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Konstantinos Papadopoulos Alexandropoulos")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    card = player.locator('section[aria-label="Analysis"] li.card').first
    expect(card).to_be_visible(timeout=SLOW)

    for section in FACILITATOR_SECTIONS:
        open_section(page, section)
        assert_no_sideways_scroll(page, section)
    for section in PLAYER_SECTIONS:
        open_section(player, section)
        assert_no_sideways_scroll(player, f"the player's {section}")
    open_section(player, "Board")

    # --- a laptop shows all five columns at once, and no text leaves its card ---
    player.set_viewport_size(LAPTOP)
    last = player.locator('section[aria-label="Done"]').bounding_box()
    assert last is not None
    assert last["x"] + last["width"] <= LAPTOP["width"]
    assert (
        player.evaluate(
            """() => [...document.querySelectorAll('.card *')].filter((e) =>
              e.getBoundingClientRect().right >
              e.closest('.card').getBoundingClientRect().right + 1).length"""
        )
        == 0
    )

    # --- on a phone one column fills the board, and the points come to the chosen card ---
    player.set_viewport_size(PHONE)
    player.get_by_role("button", name="Roll the Analysis die").click()
    player.get_by_role("group", name="Show a column").get_by_role("button", name="Analysis").click()
    expect(card).to_be_in_viewport()
    card.get_by_role("button", name="Work on it").click()
    spend = player.get_by_role("button", name="Spend", exact=True)
    expect(spend).to_be_in_viewport(ratio=1)
    player.get_by_role("button", name="Close", exact=True).click()
    expect(spend).to_be_hidden()
