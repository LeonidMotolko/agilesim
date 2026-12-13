"""Live updates over Server-Sent Events (13 December): a change one player makes reaches the
other players' pages at once, without a reload (US-04, K3: within 2 s)."""

import re
from collections.abc import Callable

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
)

# The accessible text of the status bar's mark while the page follows the live stream.
LIVE = re.compile(r"^Live\s*: changes appear as they happen$")  # a hidden span may add a space


def test_a_captain_vote_reaches_the_teammates_page_within_two_seconds(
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

    # --- Ben watches his Team section; his page follows the live stream (the status bar says
    # so, which also shows that the proxy passes the stream through without buffering it) ---
    open_section(ben, "Team")
    expect(ben.get_by_text(LIVE)).to_be_visible(timeout=SLOW)
    # Without votes the member who joined first leads the team.
    expect(ben.get_by_text("Your captain is Ann (chosen by vote).")).to_be_visible()
    ben_votes = ben.get_by_role("group", name="Vote for your captain")
    expect(ben_votes.get_by_role("radio", name="Ben (you): 0 votes")).to_be_visible()
    # A mark in Ben's page: it is gone if the page loads again.
    ben.evaluate("window.__e2eSamePage = true")

    # --- Ann votes for Ben ---
    open_section(ann, "Team")
    ann.get_by_role("group", name="Vote for your captain").get_by_role(
        "radio", name=re.compile(r"^Ben: ")
    ).check()
    ann.get_by_role("button", name="Vote", exact=True).click()

    # --- within 2 s of the click Ben is the captain on his own page, with Ann's vote counted.
    # While the stream is connected the page asks for the version only every 15 s, so this is
    # the pushed change, not a poll ---
    expect(
        ben.get_by_text("You are the captain (chosen by vote): you close the day.")
    ).to_be_visible(timeout=2_000)
    expect(ben_votes.get_by_role("radio", name="Ben (you): 1 vote")).to_be_visible(timeout=2_000)
    assert ben.evaluate("window.__e2eSamePage === true"), "Ben's page was reloaded"
    expect(ann.get_by_text("You voted for Ben.")).to_be_visible()
    expect(ben.get_by_text(LIVE)).to_be_visible()
