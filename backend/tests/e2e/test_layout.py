"""The layout on a phone, a tablet, a laptop and a projector (feedback of 23 December).

The names are the longest the server accepts, one of them a single word, because those broke the
old layout: no page may scroll sideways, and what a player needs next has to be in the window.
"""

from collections.abc import Callable

from playwright.sync_api import Locator, Page, Route, ViewportSize, expect

from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    force_close_day,
    join_code,
    join_game,
    open_section,
    unique,
)
from tests.e2e.test_accessibility import FACILITATOR_SECTIONS, PLAYER_SECTIONS

SIZES = ((320, 568), (390, 844), (768, 1024), (1280, 720), (1920, 1080))
PHONE: ViewportSize = {"width": 390, "height": 844}
TABLET: ViewportSize = {"width": 768, "height": 1024}
SMALL_LAPTOP: ViewportSize = {"width": 1024, "height": 768}
LAPTOP: ViewportSize = {"width": 1280, "height": 720}

TOP = "(e) => e.getBoundingClientRect().top"
BOTTOM = "(e) => e.getBoundingClientRect().bottom"


def settled_top(card: Locator) -> float:
    """Where the card is once the page has stopped moving after a new window size or a scroll."""
    top = card.evaluate(TOP)
    for _ in range(20):
        card.page.wait_for_timeout(150)
        last, top = top, card.evaluate(TOP)
        if last == top:
            return top
    raise AssertionError("the board keeps moving")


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

    # --- the answer to a roll that comes late does not pull the page back to the dice ---
    work = card.get_by_role("button", name="Work on it")
    spend = player.get_by_role("button", name="Spend", exact=True)
    stages = player.get_by_role("group", name="Show a column")
    player.set_viewport_size(TABLET)
    held: list[Route] = []
    player.route("**/dice", lambda route: held.append(route))
    with player.expect_request("**/dice"):
        player.get_by_role("button", name="Roll the Analysis die").click()
    stages.get_by_role("button", name="Analysis").click()
    card.evaluate("(e) => scrollBy(0, e.getBoundingClientRect().top - 200)")
    settled_top(card)
    held[0].continue_()  # only now the server hears of the roll
    expect(player.get_by_role("img", name="Analysis die shows")).to_be_attached(timeout=SLOW)
    settled_top(card)
    expect(work).to_be_in_viewport(ratio=1)

    # --- choosing a card does not move the board under the finger ---
    for size in (TABLET, SMALL_LAPTOP):
        player.set_viewport_size(size)
        if size is TABLET:
            stages.get_by_role("button", name="Analysis").click()
        card.evaluate("(e) => scrollBy(0, e.getBoundingClientRect().top - 200)")
        expect(work).to_be_in_viewport(ratio=1)
        before = settled_top(card)
        # A press at the place itself: Playwright's click may scroll the page on its own.
        box = work.bounding_box()
        assert box is not None
        player.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(player.locator(".card-selected")).to_be_visible()
        expect(spend).to_be_in_viewport(ratio=1)
        # It moves up only when the points would cover it, and then stops just above them.
        moved = before - card.evaluate(TOP)
        panel = player.get_by_role("region", name="Spend points").bounding_box()
        assert panel is not None
        assert abs(moved) <= 4 or card.evaluate(BOTTOM) >= panel["y"] - 40, f"jumped {moved} px"
        player.get_by_role("button", name="Close", exact=True).click()
        expect(work).to_be_focused()

    # --- on a phone one column fills the board, and the points come to the chosen card ---
    player.set_viewport_size(PHONE)
    stages.get_by_role("button", name="Analysis").click()
    expect(card).to_be_in_viewport()
    work.click()
    expect(spend).to_be_in_viewport(ratio=1)
    expect(work).to_be_in_viewport(ratio=1)
    panel = player.get_by_role("region", name="Spend points").bounding_box()
    assert panel is not None
    player.wait_for_function(
        "(y) => document.querySelector('.card-selected').getBoundingClientRect().bottom <= y + 1",
        arg=panel["y"],
    )

    # --- the next day the card is put back and the panel is gone ---
    open_section(page, "Teams")
    force_close_day(page, team, 1)
    expect(player.get_by_text("Day 2 of 8")).to_be_visible(timeout=SLOW)
    expect(spend).to_be_hidden()
