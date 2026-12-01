"""What a facilitator does before the game: sessions, teams, start."""

import re

from playwright.sync_api import Page, expect

from tests.e2e.conftest import (
    Account,
    add_team,
    create_session,
    join_code,
    unique,
)


def test_a_new_session_appears_in_the_list_with_its_join_code(
    page: Page, facilitator: Account
) -> None:
    name = unique("Group")

    page.get_by_label("New session name").fill(name)
    page.get_by_role("button", name="Create session").click()

    row = page.get_by_role("row").filter(has_text=name)
    expect(row).to_be_visible()
    expect(row.locator("code")).to_have_text(re.compile(r"^[A-Z0-9]{6}$"))
    expect(row).to_contain_text("lobby")


def test_an_empty_session_name_is_refused(page: Page, facilitator: Account) -> None:
    page.get_by_role("button", name="Create session").click()

    expect(page.get_by_text("Enter the session name")).to_be_visible()


def test_the_session_list_can_be_searched(page: Page, facilitator: Account) -> None:
    first, second = unique("Alpha"), unique("Beta")
    for name in (first, second):
        page.get_by_label("New session name").fill(name)
        page.get_by_role("button", name="Create session").click()
        expect(page.get_by_role("link", name=name)).to_be_visible()

    page.get_by_label("Search").fill(first)

    expect(page.get_by_role("link", name=first)).to_be_visible()
    expect(page.get_by_role("link", name=second)).to_have_count(0)


def test_the_game_cannot_start_without_a_team(page: Page, facilitator: Account) -> None:
    create_session(page, unique("Group"))

    expect(page.get_by_role("button", name="Start the game")).to_be_disabled()
    expect(page.get_by_text("Add at least one team to start.")).to_be_visible()


def test_a_team_name_can_be_used_only_once(page: Page, facilitator: Account) -> None:
    create_session(page, unique("Group"))
    add_team(page, "Rockets")

    page.get_by_label("Team name").fill("rockets")
    page.get_by_role("button", name="Add team").click()

    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_role("listitem").filter(has_text="Rockets")).to_have_count(1)


def test_starting_the_game_locks_the_teams(page: Page, facilitator: Account) -> None:
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    assert join_code(page)  # the join code is shown while the game is open

    page.get_by_role("button", name="Start the game").click()

    expect(page.locator(".session-head .status")).to_have_text("running")
    expect(page.get_by_role("button", name="Close day 1")).to_be_visible()
    expect(page.get_by_label("Team name")).to_have_count(0)
