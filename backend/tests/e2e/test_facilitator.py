"""What a facilitator does before the game: sessions, teams, start."""

import re

from playwright.sync_api import Page, expect

from tests.e2e.conftest import (
    Account,
    add_team,
    create_session,
    join_code,
    open_section,
    unique,
)

CARD_TITLE = "Investor newsletter"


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

    open_section(page, "Overview")
    page.get_by_role("button", name="Start the game").click()

    expect(page.locator(".session-head .status")).to_have_text("running")
    open_section(page, "Teams")
    expect(page.get_by_role("button", name="Close day 1 for Rockets")).to_be_visible()
    expect(page.get_by_label("Team name")).to_have_count(0)
    # The card list is fixed now; a new card goes straight onto the boards.
    open_section(page, "Cards")
    expect(page.get_by_role("heading", name="Cards", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Add a card", exact=True)).to_be_visible()


def test_a_session_has_the_number_of_days_chosen_at_creation(
    page: Page, facilitator: Account
) -> None:
    name = unique("Group")
    create_session(page, name, days=5)

    expect(page.locator(".session-head").get_by_text("5 days")).to_be_visible()
    open_section(page, "Settings")
    days = page.get_by_label("Days of the game")
    expect(days).to_have_value("5")

    # --- the lobby can still change it ---
    days.fill("6")
    page.get_by_role("button", name="Save days").click()
    expect(page.locator(".session-head").get_by_text("6 days")).to_be_visible()
    page.goto("/sessions")
    expect(page.get_by_role("row").filter(has_text=name)).to_contain_text("Day 0 of 6")


def test_the_facilitator_edits_the_cards_in_the_lobby(page: Page, facilitator: Account) -> None:
    create_session(page, unique("Group"))
    open_section(page, "Cards")
    cards = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Cards", exact=True)
    )
    # The session starts with its own copy of the scenario's cards.
    expect(cards.get_by_role("rowheader", name="ID-104")).to_be_visible()

    # --- a new card ---
    cards.get_by_label("Card title").fill(CARD_TITLE)
    cards.get_by_label("Value ($)").fill("55")
    cards.get_by_label("Development work").fill("2")
    cards.get_by_role("button", name="Add card").click()
    row = cards.get_by_role("row").filter(has_text=CARD_TITLE)
    expect(row).to_contain_text("$55")
    number = row.get_by_role("rowheader").inner_text()

    # --- edited: a higher value ---
    row.get_by_role("button", name=f"Edit {number}").click()
    expect(cards.get_by_role("heading", name=f"Edit {number}")).to_be_visible()
    expect(cards.get_by_label("Card title")).to_be_focused()
    cards.get_by_label("Value ($)").fill("65")
    cards.get_by_role("button", name="Save card").click()
    expect(row).to_contain_text("$65")
    expect(row.get_by_role("button", name=f"Edit {number}")).to_be_focused()

    # --- removed ---
    row.get_by_role("button", name=f"Remove {number}").click()
    expect(cards.get_by_role("row").filter(has_text=CARD_TITLE)).to_have_count(0)


def test_the_ai_proposes_cards_and_only_the_accepted_ones_are_saved(
    page: Page, facilitator: Account
) -> None:
    # Without an AI key on the server (as in CI) the proposals are the template set.
    create_session(page, unique("Group"))
    open_section(page, "Cards")
    cards = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Cards", exact=True)
    )
    expect(cards.get_by_role("rowheader", name="ID-104")).to_be_visible()
    before = cards.get_by_role("rowheader").count()

    cards.get_by_role("button", name="Generate with AI").click()
    generator = cards.get_by_role("region", name="Generate cards with AI")
    generator.get_by_label("What cards do you want?").fill("Cards for a fintech startup")
    generator.get_by_label("Number of cards").fill("3")
    generator.get_by_role("button", name="Generate", exact=True).click()
    proposals = generator.get_by_role("list", name="Proposed cards")
    expect(proposals.get_by_role("listitem")).to_have_count(3, timeout=20_000)

    proposals.get_by_role("button", name=re.compile(r"^Accept card 1, ")).click()
    proposals.get_by_role("button", name=re.compile(r"^Drop card 2, ")).click()
    proposals.get_by_role("button", name=re.compile(r"^Accept card 3, ")).click()
    generator.get_by_role("button", name="Add accepted cards (2)").click()

    expect(generator).to_have_count(0)
    expect(cards.get_by_role("rowheader")).to_have_count(before + 2)
