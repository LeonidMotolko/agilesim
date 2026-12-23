"""A game played from both sides: the players work the board and their captain closes the team's
day; the facilitator watches, triggers events, adds cards and can close a team's day herself."""

import re
from collections.abc import Callable

from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import (
    SLOW,
    Account,
    add_team,
    create_session,
    force_close_day,
    join_code,
    join_game,
    open_section,
    roll_all_dice,
    spend_an_analysis_point,
    unique,
    vote_captain,
)

INSTRUCTIONS = "Roll all three dice, spend points, then your captain closes the day."


def panel(page: Page, heading: str) -> Locator:
    """The facilitator's panel with this heading."""
    return page.locator("section.panel").filter(
        has=page.get_by_role("heading", name=heading, exact=True)
    )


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
    expect(player.get_by_text(INSTRUCTIONS)).to_be_visible()

    # --- the facilitator starts: day 1, five cards are pulled into Analysis; the start board
    # (Q20) already has ID-102 in Development and ID-101 in Testing ---
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    open_section(page, "Teams")
    teams = panel(page, "Teams")
    expect(teams.get_by_text("Day 1 of 8")).to_be_visible()
    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)
    development = player.locator('section[aria-label="Development"]')
    testing = player.locator('section[aria-label="Testing"]')
    expect(development.locator("li.card").filter(has_text="ID-102")).to_have_count(1)
    expect(testing.locator("li.card").filter(has_text="ID-101")).to_have_count(1)
    # Each work stage has its two columns, In progress and Done.
    expect(analysis.get_by_role("list", name="Analysis in progress cards")).to_be_visible()
    expect(analysis.get_by_role("list", name="Analysis done cards")).to_be_visible()
    expect(roll_analysis).to_be_enabled(timeout=SLOW)

    # --- the facilitator's dashboard shows the same board (US-21): Analysis, Development and
    # Testing hold 5, 1 and 1 cards, without limits ---
    open_section(page, "Dashboard")
    dashboard = panel(page, "Dashboard")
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

    # --- and spends one point on the first card: it is marked, and the spend panel names it
    # with the points it still needs ---
    first = analysis.locator("li.card").first
    first.get_by_role("button", name="Work on it").click()
    expect(first).to_contain_text("Selected")
    expect(first.get_by_text(re.compile(r"^Analysis \d+ left of \d+$"))).to_be_visible()
    expect(
        player.get_by_text(re.compile(r"^ID-\d+ needs \d+ Analysis points?; you have "))
    ).to_be_visible()
    player.get_by_role("button", name="Spend", exact=True).click()
    expect(player.get_by_role("radio", name=f"Analysis, {rolled - 1} points left")).to_be_visible()

    # --- a die can be rolled once per day: the button does not come back today ---
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_have_count(0)

    # --- the facilitator sees the team in the results ---
    open_section(page, "Results")
    expect(page.get_by_role("heading", name="Results", exact=True)).to_be_visible()
    expect(page.get_by_role("cell", name=team)).to_be_visible(timeout=SLOW)


def test_players_vote_a_captain_and_the_captain_closes_the_day(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    ann = new_player_page()
    join_game(ann, code, team, "Ann")
    ben = new_player_page()
    join_game(ben, code, team, "Ben")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    for player in (ann, ben):  # the start reloads each board and the team's members
        expect(player.locator('section[aria-label="Analysis"] li.card')).to_have_count(
            5, timeout=SLOW
        )

    # --- both players vote for Ben: he becomes the captain (the facilitator sees the votes) ---
    vote_captain(ann, "Ben")
    vote_captain(ben, "Ben")
    expect(
        ben.get_by_text("You are the captain (chosen by vote): you close the day.")
    ).to_be_visible(timeout=SLOW)
    expect(ann.get_by_text("Your captain is Ben (chosen by vote).")).to_be_visible(timeout=SLOW)
    expect(ann.get_by_text("You voted for Ben.")).to_be_visible()
    open_section(page, "Teams")
    teams = panel(page, "Teams")
    expect(teams.get_by_text("Captain: Ben (by vote)")).to_be_visible(timeout=SLOW)
    # Only the captain closes the day.
    expect(ann.get_by_role("button", name="Close day 1")).to_have_count(0)

    # --- the day can be closed only when all three dice are rolled and a point is spent ---
    close = ben.get_by_role("button", name="Close day 1")
    expect(close).to_be_disabled()
    expect(ben.get_by_role("list", name="Before the day can be closed:")).to_be_visible()
    rolled = roll_all_dice(ben)
    open_section(ben, "Team")
    expect(close).to_be_disabled()
    spend_an_analysis_point(ben, rolled)
    # The sidebar tells the captain that the day can be closed now.
    open_section(ben, "Team")
    expect(ben.get_by_role("link", name="Team, your team's day can be closed")).to_be_visible(
        timeout=SLOW
    )
    expect(close).to_be_enabled(timeout=SLOW)

    # --- the captain closes day 1: the team plays day 2, everyone sees it (US-04) ---
    close.click()
    expect(ben.get_by_text("Day 2 of 8")).to_be_visible(timeout=SLOW)
    expect(ann.get_by_text("Day 2 of 8")).to_be_visible(timeout=SLOW)
    expect(teams.get_by_text("Day 2 of 8")).to_be_visible(timeout=SLOW)
    open_section(ann, "Board")
    expect(ann.get_by_role("button", name="Roll the Analysis die")).to_be_enabled(timeout=SLOW)


def hold_the_retrospective(page: Page, player: Page, team: str) -> None:
    """Closing day 4 stops the team by itself (US-22): the facilitator is told, the players see
    their numbers on a locked board, the WIP limits stay off, and she ends it."""
    notice = page.get_by_text(f"{team} is in its retrospective after day 4 (it started by itself).")
    expect(notice).to_be_visible(timeout=SLOW)
    expect(player.get_by_role("heading", name="Retrospective 1: days 1\u20134")).to_be_visible(
        timeout=SLOW
    )
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_be_disabled()
    expect(page.locator(".session-head").get_by_text("WIP limits on")).to_have_count(0)
    page.get_by_role("link", name="Open Retrospective").click()
    page.get_by_role("button", name=f"End the retrospective of {team}").click()
    expect(notice).to_have_count(0, timeout=SLOW)
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_be_enabled(timeout=SLOW)
    open_section(page, "Teams")


def test_the_end_of_the_game_is_shown_to_the_player(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Ann")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()

    # --- the facilitator closes every day of the team herself; nobody rolls, so she is asked
    # each time before the day is forced closed. The WIP limits go on at the start of day 5,
    # which starts the team's Round 2 there ---
    open_section(page, "Teams")
    teams = panel(page, "Teams")
    for day in range(1, 9):
        expect(teams.get_by_text(f"Day {day} of 8")).to_be_visible(timeout=SLOW)
        if day == 5:
            open_section(page, "Overview")
            page.get_by_role("button", name="Switch on WIP limits").click()
            expect(page.locator(".session-head").get_by_text("WIP limits on")).to_be_visible()
        force_close_day(page, team, day)
        if day == 4:
            hold_the_retrospective(page, player, team)

    # --- after its last day the team has finished, and so has the session ---
    expect(teams.get_by_text("Finished", exact=True)).to_be_visible(timeout=SLOW)
    expect(page.locator(".session-head .status")).to_have_text("finished", timeout=SLOW)
    expect(player.get_by_text("The game is over.")).to_be_visible(timeout=SLOW)
    expect(player.get_by_role("button", name=re.compile(r"^Move to "))).to_have_count(0)
    expect(player.get_by_role("complementary", name="Your desk")).to_have_count(0)

    # --- the final screen shows both rounds side by side (US-22) ---
    open_section(page, "Results")
    expect(page.get_by_role("columnheader", name="Round 1 (days 1\u20134)")).to_be_visible()
    expect(page.get_by_role("columnheader", name="Round 2 (days 5\u20138)")).to_be_visible()

    # --- the facilitator downloads the log (US-18) under Settings ---
    open_section(page, "Settings")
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
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    open_section(page, "Teams")
    expect(page.get_by_role("button", name=f"Close day 1 for {team}")).to_be_visible()

    # --- the facilitator adds her own event with an effect: no Testing roll today. It applies
    # at once to the team's current day (no event waits any more) ---
    open_section(page, "Events")
    events = panel(page, "Events")
    expect(events.get_by_role("checkbox", name="All teams")).to_be_checked()
    events.get_by_label("Event title").fill("Testers at a fair")
    events.get_by_label("What happens").fill("All testers are away today.")
    events.get_by_label("Effect", exact=True).select_option("skip_roll")
    events.get_by_label("Stage", exact=True).select_option("testing")
    events.get_by_role("button", name="Add event").click()
    log = events.get_by_role("list", name="Events so far")
    expect(log.get_by_text("The Testing die is not rolled today")).to_be_visible()
    expect(log.get_by_text(f"{team} day 1")).to_be_visible()

    # --- the player sees the rule near the dice; only the Testing die is locked ---
    rules = player.get_by_role("list", name="Rules of today")
    expect(rules).to_contain_text("The Testing die is not rolled today", timeout=SLOW)
    expect(player.get_by_role("button", name="Roll the Testing die")).to_be_disabled()
    expect(player.get_by_text("No roll today: Testers at a fair")).to_be_visible()
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_be_enabled()


def test_a_scenario_event_is_triggered_from_the_library(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Ann")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    open_section(page, "Teams")
    expect(page.get_by_role("button", name=f"Close day 1 for {team}")).to_be_visible()

    # --- Marketing push on day 1 (no fixed event days any more): cards are pulled into
    # Analysis, and the team can work on them at once ---
    cards = player.locator('section[aria-label="Analysis"] li.card')
    expect(cards).to_have_count(5, timeout=SLOW)
    open_section(page, "Events")
    events = panel(page, "Events")
    events.get_by_text("Ready-made events (5)").click()
    events.get_by_role("button", name="Trigger Marketing push").click()
    log = events.get_by_role("list", name="Events so far")
    expect(log.get_by_text("Marketing push", exact=True)).to_be_visible()
    expect(cards.nth(5)).to_be_visible(timeout=SLOW)
    expect(cards.nth(5).get_by_role("button", name="Work on it")).to_be_enabled()


def test_a_card_finishes_overnight_and_a_planned_event_comes_with_the_new_day(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    """Feedback of 23 December: a card finished today moves on tomorrow, and an event planned
    in the lobby happens by itself on its day."""
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)

    # --- the facilitator plans an event for day 2 before the game starts ---
    open_section(page, "Events")
    events = panel(page, "Events")
    events.get_by_text("Ready-made events (5)").click()
    events.get_by_label("When Testing pile-up happens").select_option("2")
    events.get_by_role("button", name="Plan Testing pile-up").click()
    planned = events.get_by_role("list", name="Planned events")
    expect(planned.get_by_text("Testing pile-up", exact=True)).to_be_visible()

    player = new_player_page()
    join_game(player, code, team, "Ann")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)

    # --- a card with one square of Analysis work, so that any die finishes it ---
    open_section(page, "Cards")
    add = panel(page, "Add a card")
    add.get_by_label("Card title").fill("Tiny fix")
    add.get_by_label("Value ($)").fill("5")
    add.get_by_label("Analysis work").fill("1")
    add.get_by_label("Development work").fill("1")
    add.get_by_label("Column").select_option("analysis")
    add.get_by_role("button", name="Add the card").click()
    card = analysis.locator("li.card").filter(has_text="Tiny fix")
    expect(card).to_be_visible(timeout=SLOW)
    player.get_by_role("button", name="Roll the Analysis die").click()
    card.get_by_role("button", name="Work on it").click()
    player.get_by_role("button", name="Spend", exact=True).click()

    # --- finished: it stays in progress and cannot move today ---
    in_progress = player.get_by_role("list", name="Analysis in progress cards")
    waiting = in_progress.locator("li.card").filter(has_text="Tiny fix")
    expect(waiting).to_contain_text("Finished today: moves on from day 2", timeout=SLOW)
    expect(waiting.get_by_role("button")).to_have_count(0)
    expect(player.get_by_text("Testing pile-up")).to_have_count(0)  # still a surprise

    # --- the next day it is under Done, moves on and can be worked on at once ---
    open_section(page, "Teams")
    force_close_day(page, team, 1)
    done = player.get_by_role("list", name="Analysis done cards")
    ready = done.locator("li.card").filter(has_text="Tiny fix")
    expect(ready).to_be_visible(timeout=SLOW)
    ready.get_by_role("button", name="Move to Development").click()
    moved = player.locator('section[aria-label="Development"] li.card').filter(has_text="Tiny fix")
    expect(moved.get_by_role("button", name="Work on it")).to_be_enabled(timeout=SLOW)

    # --- and the planned event has happened by itself ---
    expect(player.get_by_text("Testing pile-up").first).to_be_visible(timeout=SLOW)
    open_section(page, "Events")
    log = panel(page, "Events").get_by_role("list", name="Events so far")
    expect(log.get_by_text("Testing pile-up", exact=True)).to_be_visible(timeout=SLOW)
    expect(log.get_by_text(f"{team} day 2")).to_be_visible()


def test_a_card_added_during_the_game_appears_on_the_player_board(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    team = unique("Rockets")
    create_session(page, unique("Group"))
    add_team(page, team)
    code = join_code(page)
    player = new_player_page()
    join_game(player, code, team, "Ann")
    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()
    analysis = player.locator('section[aria-label="Analysis"]')
    expect(analysis.locator("li.card")).to_have_count(5, timeout=SLOW)

    # --- the facilitator writes a card into Analysis of every team ---
    open_section(page, "Cards")
    add = panel(page, "Add a card")
    expect(add.get_by_role("checkbox", name="All teams")).to_be_checked()
    add.get_by_label("Card title").fill("Chatbot for support")
    add.get_by_label("Value ($)").fill("70")
    add.get_by_label("Analysis work").fill("2")
    add.get_by_label("Development work").fill("3")
    add.get_by_label("Column").select_option("analysis")
    add.get_by_role("button", name="Add the card").click()
    expect(
        add.get_by_text(re.compile(r"Chatbot for support is in Analysis of every team"))
    ).to_be_visible()

    # --- the player sees it at once; the team can work on it today ---
    card = analysis.locator("li.card").filter(has_text="Chatbot for support")
    expect(card).to_be_visible(timeout=SLOW)
    expect(card.get_by_role("button", name="Work on it")).to_be_enabled()

    # --- a second card goes to the backlog ---
    add.get_by_label("Card title").fill("Referral programme")
    add.get_by_label("Value ($)").fill("40")
    add.get_by_label("Testing work").fill("1")
    add.get_by_label("Column").select_option("backlog")
    add.get_by_role("button", name="Add the card").click()
    backlog = player.locator('section[aria-label="Backlog"]')
    expect(backlog.locator("li.card").filter(has_text="Referral programme")).to_be_visible(
        timeout=SLOW
    )
