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


def create_session(page: Page, name: str, days: int | None = None) -> None:
    """Create a game session on the sessions page (8 days unless ``days``) and open it."""
    page.get_by_label("New session name").fill(name)
    if days is not None:
        page.get_by_label("Days", exact=True).fill(str(days))
    page.get_by_role("button", name="Create session").click()
    page.get_by_role("link", name=name).click()
    expect(page.get_by_role("heading", name=name)).to_be_visible()


def open_section(page: Page, name: str) -> None:
    """Open a section of a session page from its sidebar (feedback of 13 December).

    The link's name may carry a badge after a comma ("Team, your team's day can be closed"),
    so it is matched up to that comma; the open section is marked with aria-current.
    """
    nav = page.get_by_role("navigation", name="Session sections")
    link = nav.get_by_role("link", name=re.compile(rf"^{re.escape(name)}(,|$)"))
    link.click()
    expect(link).to_have_attribute("aria-current", "page")


def add_team(page: Page, name: str) -> None:
    """Add a team in the facilitator's Teams section (Startup Flow and LegoScrum)."""
    open_section(page, "Teams")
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


def vote_captain(player: Page, member: str) -> None:
    """The player votes for a member of her team as captain ("Ann (you): 0 votes" for herself).

    The vote is in the player's Team section; once it is saved the form gives way to "You
    voted for ...".
    """
    open_section(player, "Team")
    votes = player.get_by_role("group", name="Vote for your captain")
    votes.get_by_role("radio", name=re.compile(rf"^{re.escape(member)}( \(you\))?: ")).check()
    player.get_by_role("button", name="Vote", exact=True).click()
    expect(player.get_by_role("button", name="Change vote")).to_be_visible(timeout=SLOW)


def roll_all_dice(player: Page) -> int:
    """Roll the three dice of the day (Board section); returns the face of the Analysis die."""
    open_section(player, "Board")
    rolled = 0
    for stage in ("Analysis", "Development", "Testing"):
        player.get_by_role("button", name=f"Roll the {stage} die").click()
        face = player.get_by_role("img", name=re.compile(rf"^{stage} die shows [1-6]$"))
        expect(face).to_be_visible(timeout=SLOW)
        if stage == "Analysis":
            rolled = int((face.get_attribute("aria-label") or "").rsplit(" ", 1)[1])
    return rolled


def spend_an_analysis_point(player: Page, rolled: int) -> None:
    """Spend one Analysis point on the first card in Analysis (Board section)."""
    open_section(player, "Board")
    analysis = player.locator('section[aria-label="Analysis"]')
    analysis.locator("li.card").first.get_by_role("button", name="Work on it").click()
    player.get_by_role("radio", name=f"Analysis, {rolled} points left").click()
    player.get_by_role("button", name="Spend", exact=True).click()
    expect(player.get_by_role("radio", name=f"Analysis, {rolled - 1} points left")).to_be_visible()


def force_close_day(page: Page, team: str, day: int) -> None:
    """The facilitator closes a team's day although nobody rolled or spent (she is asked first).

    It happens in the Teams section, which stays open afterwards.
    """
    open_section(page, "Teams")
    page.get_by_role("button", name=f"Close day {day} for {team}").click()
    check = page.get_by_role("region", name=f"Before closing day {day} of {team}")
    expect(check).to_be_focused()
    check.get_by_role("button", name=f"Close day {day} anyway").click()
    expect(check).to_have_count(0)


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
