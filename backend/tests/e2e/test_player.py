"""Joining a game as a player, and what a player may not do."""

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


def test_a_join_code_must_have_six_characters(page: Page) -> None:
    page.goto("/join")

    page.get_by_label("Join code", exact=True).fill("AB1")
    page.get_by_role("button", name="Find my game").click()

    expect(page.get_by_text("The join code has 6 letters or digits")).to_be_visible()


def test_an_unknown_join_code_is_explained(page: Page) -> None:
    page.goto("/join")

    page.get_by_label("Join code", exact=True).fill("ZZZZZZ")
    page.get_by_role("button", name="Find my game").click()

    expect(page.get_by_role("alert")).to_contain_text("No game has this code")


def test_joining_needs_a_name_and_consent(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    code = join_code(page)

    player = new_player_page()
    player.goto("/join")
    player.get_by_label("Join code", exact=True).fill(code)
    player.get_by_role("button", name="Find my game").click()
    player.get_by_role("button", name="Join", exact=True).click()

    expect(player.get_by_text("Enter the name")).to_be_visible()
    expect(player.get_by_text("Agree to the processing of the game data to play")).to_be_visible()
    expect(player).to_have_url(re.compile(r"/join$"))


def test_a_player_joins_a_team_and_sees_an_empty_board_before_the_start(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    code = join_code(page)

    player = new_player_page()
    join_game(player, code, "Rockets", "Ann")

    # The board opens first; the status bar names the player and her team.
    expect(player.get_by_text("Playing as Ann in Rockets")).to_be_visible(timeout=SLOW)
    expect(player.get_by_role("button", name="Roll the Analysis die")).to_be_disabled()
    # The instructions of a day and the captain vote are there from the lobby on.
    expect(
        player.get_by_text("Roll all three dice, spend points, then your captain closes the day.")
    ).to_be_visible()
    # The sidebar asks for the vote until the player has voted.
    open_section(player, "Team")
    expect(player.get_by_role("group", name="Vote for your captain")).to_be_visible()
    expect(player.get_by_role("link", name="Team, vote for your captain")).to_be_visible()
    open_section(player, "Help")
    expect(player.get_by_text("My rejoin code")).to_be_visible()
    # The open section is in the address, so a reload keeps it.
    expect(player).to_have_url(re.compile(r"/play\?view=help$"))
    player.reload()
    expect(player.get_by_role("heading", name="How to play")).to_be_visible()


def test_a_player_cannot_open_the_facilitator_pages(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    code = join_code(page)

    player = new_player_page()
    join_game(player, code, "Rockets", "Ann")
    player.goto("/sessions")

    expect(player.get_by_text("You do not have access to this page.")).to_be_visible()


def test_the_facilitator_puts_a_waiting_player_into_a_team(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    # US-03: a player may join without choosing; the start waits until everybody has a team.
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    code = join_code(page)

    player = new_player_page()
    player.goto("/join")
    player.get_by_label("Join code", exact=True).fill(code)
    player.get_by_role("button", name="Find my game").click()
    player.get_by_label("The facilitator puts me in a team").check()
    player.get_by_label("Your name").fill("Ben")
    player.get_by_label("I agree that my game actions are recorded").check()
    player.get_by_role("button", name="Join", exact=True).click()
    expect(
        player.get_by_text("Your facilitator is putting the players into teams.")
    ).to_be_visible()

    # The sidebar marks the Participants section; the section says who has no team.
    open_section(page, "Participants")
    expect(page.get_by_role("status").filter(has_text="1 participant has no team")).to_be_visible(
        timeout=SLOW
    )
    page.get_by_role("combobox", name="Team of Ben").select_option(label="Rockets")

    expect(player.get_by_role("heading", name="Your board")).to_be_visible(timeout=SLOW)
    expect(player.get_by_text("Playing as Ben")).to_be_visible()


def test_a_player_answers_the_confidence_question(
    page: Page, facilitator: Account, new_player_page: Callable[[], Page]
) -> None:
    # US-25: the question before the game; the facilitator sees the answer under the name.
    create_session(page, unique("Group"))
    add_team(page, "Rockets")
    code = join_code(page)

    player = new_player_page()
    join_game(player, code, "Rockets", "Ann")
    open_section(player, "Survey")
    expect(player.get_by_role("heading", name="How confident are you in Kanban?")).to_be_visible()
    player.get_by_role("button", name="4 of 5", exact=True).click()
    expect(player.get_by_text("Thank you for your answer.")).to_be_visible()

    page.reload()
    open_section(page, "Participants")
    survey = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Confidence survey", exact=True)
    )
    answers = survey.get_by_role("row").filter(has_text="Ann").get_by_role("cell")
    expect(answers.first).to_have_text("4", timeout=SLOW)
    expect(answers.nth(1)).to_have_text("\u2013")
