"""Public pages and the route guards."""

import re

from playwright.sync_api import Page, expect


def test_home_page_offers_both_ways_in(page: Page) -> None:
    page.goto("/")

    expect(page.get_by_role("heading", name="Run a startup on a Kanban board")).to_be_visible()
    expect(page.get_by_role("link", name="Join a game").first).to_be_visible()
    expect(page.get_by_role("link", name="Facilitator sign in").first).to_be_visible()


def test_footer_shows_that_the_api_is_online(page: Page) -> None:
    page.goto("/")

    expect(page.get_by_test_id("api-status")).to_have_attribute("data-status", "online")


def test_unknown_address_shows_the_not_found_page(page: Page) -> None:
    page.goto("/there-is-nothing-here")

    expect(page.get_by_role("heading", name="Page not found")).to_be_visible()
    page.get_by_role("link", name="Back to the start").click()
    expect(page).to_have_url(re.compile(r"/$"))


def test_facilitator_pages_send_a_visitor_to_sign_in(page: Page) -> None:
    page.goto("/sessions")

    expect(page).to_have_url(re.compile(r"/login$"))
    expect(page.get_by_role("heading", name="Facilitator sign in")).to_be_visible()


def test_player_page_sends_a_visitor_to_join(page: Page) -> None:
    page.goto("/play")

    expect(page).to_have_url(re.compile(r"/join$"))
    expect(page.get_by_role("heading", name="Join a game")).to_be_visible()
