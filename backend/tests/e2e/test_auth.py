"""Registration, sign-in and sign-out of a facilitator."""

import re

from playwright.sync_api import Page, expect

from tests.e2e.conftest import PASSWORD, Account, register, unique


def test_registration_form_checks_the_input_before_sending_it(page: Page) -> None:
    page.goto("/register")

    page.get_by_label("Email").fill("not-an-email")
    page.get_by_label("Password").fill("short")
    page.get_by_role("button", name="Create account").click()

    expect(page.get_by_text("Enter a valid email address")).to_be_visible()
    expect(page.get_by_text("Enter your name")).to_be_visible()
    expect(page.get_by_text("Use at least 10 characters")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/register$"))


def test_facilitator_registers_and_lands_on_the_sessions_page(page: Page) -> None:
    register(page, f"{unique('e2e')}@example.com")

    expect(page).to_have_url(re.compile(r"/sessions$"))
    expect(page.get_by_text("No sessions yet. Create the first one above.")).to_be_visible()


def test_the_same_email_cannot_register_twice(page: Page, facilitator: Account) -> None:
    page.get_by_role("button", name="Sign out").click()
    page.goto("/register")

    page.get_by_label("Email").fill(facilitator.email)
    page.get_by_label("Your name").fill("Someone else")
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Create account").click()

    expect(page.get_by_role("alert")).to_have_text("An account with this e-mail already exists")


def test_sign_out_and_sign_in_again(page: Page, facilitator: Account) -> None:
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("link", name="Facilitator sign in").first).to_be_visible()

    page.goto("/login")
    page.get_by_label("Email").fill(facilitator.email)
    page.get_by_label("Password").fill(facilitator.password)
    page.get_by_role("button", name="Sign in").click()

    expect(page.get_by_role("heading", name="Your sessions")).to_be_visible()


def test_wrong_password_is_explained_and_nobody_is_signed_in(
    page: Page, facilitator: Account
) -> None:
    page.get_by_role("button", name="Sign out").click()
    page.goto("/login")

    page.get_by_label("Email").fill(facilitator.email)
    page.get_by_label("Password").fill("not-the-password")
    page.get_by_role("button", name="Sign in").click()

    expect(page.get_by_role("alert")).to_have_text("Wrong e-mail or password")
    expect(page).to_have_url(re.compile(r"/login$"))


def test_the_session_survives_a_page_reload(page: Page, facilitator: Account) -> None:
    page.reload()

    expect(page.get_by_role("heading", name="Your sessions")).to_be_visible()
