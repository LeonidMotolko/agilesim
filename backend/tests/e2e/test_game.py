"""A game played from both sides: the facilitator runs the days, a player works the board."""

import re
from collections.abc import Callable

from playwright.sync_api import Page, expect

from agilesim.core.constants import FIRST_ROUND_LAST_DAY
from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    join_code,
    join_game,
    unique,
)

EVENT_DAYS = (2, 3, 4, 6, 7)  # days with a scenario event (Startup Flow)


def test_a_day_of_the_game(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    # --- the facilitator prepares the game ---
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)

    # --- a player joins and waits; the dice are locked until the game starts ---
    player = new_player_page()
    join_game(player, code, team, "Ann")
    roll_analysis = player.get_by_role("button", name="Roll the Analysis die")
    expect(roll_analysis).to_be_disabled()

    # --- the facilitator starts: day 1, five cards are pulled into Analysis; the start board
    # (Q20) already has ID-102 in Development and ID-101 in Testing ---
    page.get_by_role("button", name="Start the game").click()
    expect(page.get_by_role("button", name="Close day 1")).to_be_visible()
    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)
    development = player.locator('section[aria-label="Development"]')
    testing = player.locator('section[aria-label="Testing"]')
    expect(development.locator("li.card").filter(has_text="ID-102")).to_have_count(1)
    expect(testing.locator("li.card").filter(has_text="ID-101")).to_have_count(1)
    expect(roll_analysis).to_be_enabled(timeout=SLOW)

    # --- the facilitator's dashboard shows the same board (US-21): Analysis, Development and
    # Testing hold 5, 1 and 1 cards, without limits in Round 1 ---
    dashboard = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Dashboard", exact=True)
    )
    columns = dashboard.get_by_role("row").filter(has_text=team).get_by_role("cell")
    expect(columns.nth(1)).to_have_text("5", timeout=SLOW)
    expect(columns.nth(2)).to_have_text("1")
    expect(columns.nth(3)).to_have_text("1")

    # --- the player rolls the Analysis die: a face from 1 to 6 appears ---
    roll_analysis.click()
    face = player.get_by_role("img", name=re.compile(r"^Analysis die shows [1-6]$"))
    expect(face).to_be_visible()
    label = face.get_attribute("aria-label") or ""
    rolled = int(label.rsplit(" ", 1)[1])
    source = player.get_by_role("radio", name=f"Analysis, {rolled} points left")
    expect(source).to_be_visible()

    # --- and spends one point on the first card ---
    analysis.locator("li.card").first.get_by_role("button", name="Work on it").click()
    player.get_by_role("button", name="Spend", exact=True).click()
    expect(player.get_by_role("radio", name=f"Analysis, {rolled - 1} points left")).to_be_visible()

    # --- a die can be rolled once per day: the button does not come back today ---
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_have_count(0)

    # --- the facilitator sees the team in the results and closes the day ---
    expect(page.get_by_role("heading", name="Results")).to_be_visible()
    expect(page.get_by_role("cell", name=team)).to_be_visible(timeout=SLOW)
    page.get_by_role("button", name="Close day 1").click()
    expect(page.get_by_role("button", name="Close day 2")).to_be_visible()

    # --- day 2: Marketing push waits, so the dice stay locked until it is decided (Q19) ---
    roll_again = player.get_by_role("button", name="Roll the Analysis die")
    expect(roll_again).to_be_disabled(timeout=SLOW)
    events = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Events", exact=True)
    )
    events.get_by_role("button", name="Dismiss").click()
    expect(roll_again).to_be_enabled(timeout=SLOW)  # live update (US-04)


def test_the_end_of_the_game_is_shown_to_the_player(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Ann")
    page.get_by_role("button", name="Start the game").click()

    step = page.get_by_role("region", name="Current step")
    events = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Events", exact=True)
    )
    roll_analysis = player.get_by_role("button", name="Roll the Analysis die")
    for day in range(1, 8):
        if day in EVENT_DAYS:  # the step bar asks to decide the event; closing waits for it
            expect(step).to_contain_text(f"Day {day}: confirm the event")
            expect(page.get_by_role("button", name=f"Close day {day}")).to_be_disabled()
            if day == 2:  # the players wait for the decision before they roll (Q19)
                waiting = player.get_by_role("status").filter(
                    has_text="Wait for the facilitator to decide the event of the day"
                )
                expect(waiting).to_be_visible(timeout=SLOW)
                expect(roll_analysis).to_be_disabled()
            events.get_by_role("button", name="Dismiss").click()
            if day == 2:  # dismissed: the dice are free again (live update, US-04)
                expect(roll_analysis).to_be_enabled(timeout=SLOW)
        page.get_by_role("button", name=f"Close day {day}").click()
        if day == FIRST_ROUND_LAST_DAY:  # the end of Round 1: the WIP limits are offered
            check = page.get_by_role("region", name="Before closing the day")
            expect(check.get_by_role("checkbox")).to_be_checked()
            check.get_by_role("button", name=f"Confirm: close day {day}").click()
        next_label = f"Close day {day + 1}" if day < 7 else "Finish the game"
        expect(page.get_by_role("button", name=next_label)).to_be_visible()
    page.get_by_role("button", name="Finish the game").click()

    expect(page.locator(".session-head .status")).to_have_text("finished")
    expect(page.get_by_text("WIP limits on")).to_be_visible()  # switched on at the end of day 4
    expect(player.get_by_text("The game is over.")).to_be_visible(timeout=SLOW)
    expect(player.get_by_role("button", name=re.compile(r"^Move to "))).to_have_count(0)

    # --- the final screen shows both rounds side by side (US-22) ---
    expect(page.get_by_role("columnheader", name="Round 1 (days 1\u20134)")).to_be_visible()
    expect(page.get_by_role("columnheader", name="Round 2 (days 5\u20138)")).to_be_visible()

    # --- the facilitator downloads the log (US-18) ---
    for button, extension in (("XLSX (a sheet per team)", "xlsx"), ("CSV (every move)", "csv")):
        with page.expect_download() as downloaded:
            page.get_by_role("button", name=button).click()
        assert downloaded.value.suggested_filename.endswith(f"_log.{extension}")


def test_an_own_event_with_an_effect_is_enforced_on_the_player_board(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Ann")
    page.get_by_role("button", name="Start the game").click()
    expect(page.get_by_role("button", name="Close day 1")).to_be_visible()

    # --- the facilitator adds her own event with an effect: no Testing roll today ---
    events = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Events", exact=True)
    )
    events.get_by_label("Event title").fill("Testers at a fair")
    events.get_by_label("What happens").fill("All testers are away today.")
    events.get_by_label("Effect", exact=True).select_option("skip_roll")
    events.get_by_label("Stage", exact=True).select_option("testing")
    events.get_by_role("button", name="Add event").click()
    expect(events.get_by_text("The Testing die is not rolled today")).to_be_visible()
    events.get_by_role("button", name="Apply").click()

    # --- the player sees the rule near the dice; only the Testing die is locked ---
    rules = player.get_by_role("list", name="Rules of today")
    expect(rules).to_contain_text("The Testing die is not rolled today", timeout=SLOW)
    expect(player.get_by_role("button", name="Roll the Testing die")).to_be_disabled()
    expect(player.get_by_text("No roll today: Testers at a fair")).to_be_visible()
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_be_enabled()
