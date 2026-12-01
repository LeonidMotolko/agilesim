"""End-to-end tests: a real browser (Playwright) against the running application.

They need the whole stack (``docker compose up``) with the demo data loaded, because a game
cannot start without the scenario's backlog cards. Point the tests at the app with

    E2E_BASE_URL=http://localhost:8080 uv run pytest tests/e2e --no-cov

Without ``E2E_BASE_URL`` every test in this folder is skipped, so a plain ``pytest`` run (unit and
database tests) never needs a browser.
"""

import os
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

HERE = Path(__file__).parent
PASSWORD = "e2e-long-password"
# The board is polled every 3 s and the session every 5 s: give a screen a few rounds.
SLOW = 20_000

expect.set_options(timeout=10_000)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("E2E_BASE_URL"):
        return
    skip = pytest.mark.skip(reason="set E2E_BASE_URL (for example http://localhost:8080) to run")
    for item in items:
        if HERE in Path(str(item.path)).parents:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def base_url() -> str:
    """Overrides the option of pytest-playwright: the address comes from E2E_BASE_URL."""
    return os.environ.get("E2E_BASE_URL", "http://localhost:8080").rstrip("/")


@dataclass(frozen=True)
class Account:
    email: str
    password: str = PASSWORD


def unique(prefix: str) -> str:
    """A name nobody used before, so tests do not depend on the data of earlier runs."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def register(page: Page, email: str, name: str = "Test Facilitator") -> None:
    """Create a facilitator account through the registration form."""
    page.goto("/register")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Your name").fill(name)
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Create account").click()
    expect(page.get_by_role("heading", name="Your sessions")).to_be_visible()


def create_session(page: Page, name: str) -> None:
    """Create a game session on the sessions page and open it."""
    page.get_by_label("New session name").fill(name)
    page.get_by_role("button", name="Create session").click()
    page.get_by_role("link", name=name).click()
    expect(page.get_by_role("heading", name=name)).to_be_visible()


def add_team(page: Page, name: str) -> None:
    page.get_by_label("Team name").fill(name)
    page.get_by_role("button", name="Add team").click()
    expect(page.get_by_role("listitem").filter(has_text=name)).to_be_visible()


def join_code(page: Page) -> str:
    code = page.locator("code.join-code").inner_text().strip()
    assert re.fullmatch(r"[A-Z0-9]{6}", code), code
    return code


def join_game(page: Page, code: str, team: str, player: str) -> None:
    """Join a team as a player: code, team, name and consent."""
    page.goto("/join")
    page.get_by_label("Join code", exact=True).fill(code)
    page.get_by_role("button", name="Find my game").click()
    page.get_by_label(team).check()
    page.get_by_label("Your name").fill(player)
    page.get_by_label("I agree that my game actions are recorded").check()
    page.get_by_role("button", name="Join", exact=True).click()
    expect(page.get_by_role("heading", name="Your board")).to_be_visible()


@pytest.fixture
def facilitator(page: Page) -> Account:
    """A freshly registered facilitator, signed in on ``page``."""
    account = Account(email=f"{unique('e2e')}@example.com")
    register(page, account.email)
    return account


@pytest.fixture
def new_player_page(browser: Browser, base_url: str) -> Iterator[Callable[[], Page]]:
    """Opens another browser context: a second person with their own storage."""
    contexts = []

    def make() -> Page:
        context = browser.new_context(base_url=base_url)
        contexts.append(context)
        return context.new_page()

    yield make
    for context in contexts:
        context.close()
