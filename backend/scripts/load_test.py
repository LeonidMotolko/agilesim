"""Load test of the live updates (K3, NFR-01, NFR-02) with 36 players and the facilitator.

The script registers a throw-away facilitator, creates a session with 6 teams of 6 players and
starts the game. Every player and the facilitator then behave like the pages of the frontend:

* one event stream each (``GET /sessions/{id}/live``);
* a player loads the board after a change of the team, and the session and the events after a
  change of the session; changes that arrive during a load are answered by one more load;
* the facilitator, with the Dashboard section open, loads the version, the dashboard and the
  teams after every change, and the session, the events and the participants after a change of
  the session;
* everybody checks the version every 15 s as a safety net.

All six teams play at the same time for ``--days`` days: one player per team rolls the three dice
and spends a point, with a pause of ``--think`` seconds between two actions (a team of people is
slower), then the facilitator closes the day. For every action the script measures from sending it

* the answer itself (NFR-02: p95 at most 500 ms);
* until each team mate has the new board (NFR-01);
* until the facilitator has the new dashboard (K3, US-21: p95 at most 2 s).

It prints p50, p95 and the maximum, and exits with 1 when K3 or NFR-01 is missed.

    uv run python scripts/load_test.py --base-url https://agilesim.onrender.com/api/v1
    uv run python scripts/load_test.py --base-url http://localhost:8080/api/v1 --days 2

Run it against a test deployment or locally (Compose: http://localhost:8080/api/v1 through
nginx, or http://localhost:8000/v1 straight to the API): it creates real data.
"""

import argparse
import asyncio
import contextlib
import json
import random
import secrets
import statistics
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

TEAMS = 6
PLAYERS_PER_TEAM = 6
SAFETY_POLL_SECONDS = 15.0
TARGET_SECONDS = 2.0
ANSWER_TARGET_SECONDS = 0.5
SETTLE_SECONDS = 10.0
STAGES = ("analysis", "development", "testing")
WAKE_EVENTS = ("ready", "change", "resync")


@dataclass
class Page:
    """An open page: what it loads after a change, and when it had the data of which change."""

    headers: dict[str, str]
    version_url: str
    # The data that follow a change of a team, and those that follow a change of the session.
    team_urls: tuple[str, ...]
    session_urls: tuple[str, ...]
    # The facilitator's page asks for the version first; a player's page takes it from the event.
    asks_version: bool = False
    connected: asyncio.Event = field(default_factory=asyncio.Event)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    waiting: list[tuple[str, float]] = field(default_factory=list)
    # (id of the changed team or session, when the event came, when the new data were loaded)
    shown: list[tuple[str, float, float]] = field(default_factory=list)
    team_changed: bool = False
    session_changed: bool = False


@dataclass
class Team:
    id: str
    players: list[Page]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def load_changes(client: httpx.AsyncClient, page: Page) -> None:
    """Loads what changed; changes that come during a load are answered by the next one.

    The change counts as shown when the first of ``team_urls`` is there: the board of a player,
    the dashboard of the facilitator."""

    async def load(url: str) -> float:
        response = await client.get(url, headers=page.headers)
        response.raise_for_status()
        return time.monotonic()

    while True:
        await page.wake.wait()
        page.wake.clear()
        answered, page.waiting = page.waiting, []
        urls: tuple[str, ...] = ()
        if page.team_changed:
            urls += page.team_urls
        if page.session_changed:
            urls += page.session_urls
        page.team_changed = page.session_changed = False
        try:
            if page.asks_version:
                await load(page.version_url)
            loaded = await asyncio.gather(*(load(url) for url in urls))
        except httpx.HTTPError as error:
            print(f"a load failed: {error!r}", file=sys.stderr)
            continue
        page.shown += [(changed, came, loaded[0]) for changed, came in answered]


async def safety_check(client: httpx.AsyncClient, page: Page) -> None:
    while True:
        await asyncio.sleep(SAFETY_POLL_SECONDS)
        with contextlib.suppress(httpx.HTTPError):  # the next check follows anyway
            await client.get(page.version_url, headers=page.headers)


async def read_events(
    response: httpx.Response, on_event: Callable[[str, dict[str, Any]], Awaitable[None]]
) -> None:
    """Calls ``on_event`` with the name and the data of every event (comments skipped)."""
    name: str | None = None
    data = "{}"
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            name = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data = line.removeprefix("data:").strip()
        elif line == "" and name is not None:
            await on_event(name, json.loads(data))
            name, data = None, "{}"


async def follow(client: httpx.AsyncClient, session_id: str, page: Page) -> None:
    """The page's event stream, reconnected when it ends; runs until cancelled."""

    async def on_event(name: str, data: dict[str, Any]) -> None:
        if name not in WAKE_EVENTS:
            return
        if name == "ready":
            page.connected.set()
        if name == "change":
            page.waiting.append((str(data["id"]), time.monotonic()))
        page.team_changed = page.team_changed or data.get("scope") != "session"
        page.session_changed = page.session_changed or data.get("scope") != "team"
        page.wake.set()

    url = f"/sessions/{session_id}/live"
    while True:
        try:
            async with client.stream(
                "GET", url, headers=page.headers, timeout=httpx.Timeout(60, read=None)
            ) as response:
                response.raise_for_status()
                await read_events(response, on_event)
        except httpx.HTTPError as error:
            print(f"a stream broke: {error!r}", file=sys.stderr)
            await asyncio.sleep(1)


def percentiles(values: list[float]) -> tuple[float, float, float]:
    ordered = sorted(values)
    p95 = ordered[max(int(len(ordered) * 0.95) - 1, 0)]
    return statistics.median(ordered), p95, ordered[-1]


def report(label: str, values: list[float]) -> float:
    p50, p95, worst = percentiles(values)
    print(f"{label}: p50 {p50:.2f} s, p95 {p95:.2f} s, max {worst:.2f} s ({len(values)})")
    return p95


async def set_up(client: httpx.AsyncClient) -> tuple[str, Page, list[Team]]:
    """A started session with TEAMS teams of PLAYERS_PER_TEAM players."""
    email = f"load-{secrets.token_hex(4)}@example.com"
    registered = await client.post(
        "/auth/register",
        json={"email": email, "display_name": "Load test", "password": secrets.token_urlsafe(16)},
    )
    registered.raise_for_status()
    facilitator = bearer(registered.json()["access_token"])
    body = {"name": "Load test", "retro_after_day": None}
    session = (await client.post("/sessions", json=body, headers=facilitator)).json()
    session_url = f"/sessions/{session['id']}"
    teams: list[Team] = []
    for number in range(TEAMS):
        created = await client.post(
            f"{session_url}/teams", json={"name": f"Team {number + 1}"}, headers=facilitator
        )
        created.raise_for_status()
        team_id = created.json()["id"]
        players = []
        for player in range(PLAYERS_PER_TEAM):
            joined = await client.post(
                "/join",
                json={
                    "join_code": session["join_code"],
                    "display_name": f"P{number + 1}-{player + 1}",
                    "team_id": team_id,
                    "consent": True,
                },
            )
            joined.raise_for_status()
            players.append(
                Page(
                    headers=bearer(joined.json()["access_token"]),
                    version_url=f"/teams/{team_id}/version",
                    team_urls=(f"/teams/{team_id}/board",),
                    session_urls=(session_url, f"{session_url}/events"),
                )
            )
        teams.append(Team(team_id, players))
    started = await client.post(f"{session_url}/start", headers=facilitator)
    started.raise_for_status()
    screen = Page(
        headers=facilitator,
        version_url=f"{session_url}/version",
        team_urls=tuple(f"{session_url}/{path}" for path in ("dashboard", "teams")),
        session_urls=(session_url, f"{session_url}/events", f"{session_url}/participants"),
        asks_version=True,
    )
    return session["id"], screen, teams


@dataclass
class Action:
    team: Team
    sent: float
    answered: float


async def play(
    client: httpx.AsyncClient, team: Team, facilitator: Page, days: int, think: float
) -> list[Action]:
    """One team plays its days; the pauses are random, so the teams do not act in step."""
    player = team.players[0]
    done: list[Action] = []

    async def act(path: str, body: dict[str, Any], headers: dict[str, str]) -> None:
        await asyncio.sleep(random.uniform(0.5, 1.5) * think)
        sent = time.monotonic()
        try:
            response = await client.post(f"/teams/{team.id}/{path}", json=body, headers=headers)
        except httpx.HTTPError as error:
            print(f"{path}: {error!r}", file=sys.stderr)
            return
        if response.status_code == 200:
            done.append(Action(team, sent, time.monotonic()))
        else:
            print(f"{path}: {response.status_code} {response.text}", file=sys.stderr)

    for day in range(1, days + 1):
        for stage in STAGES:
            await act("dice", {"stage": stage}, player.headers)
        board = (await client.get(player.team_urls[0], headers=player.headers)).json()
        card = next(
            (
                c
                for c in board["cards"]
                if c["stage"] == "analysis" and c["squares_left"].get("analysis")
            ),
            None,
        )
        if card is not None:
            spend = {
                "card_id": card["id"],
                "source_stage": "analysis",
                "points": 1,
                "request_id": str(uuid.uuid4()),
            }
            await act("spend", spend, player.headers)
        await act("next-day", {"expected_day": day, "force": True}, facilitator.headers)
    return done


def shown_after(page: Page, action: Action) -> float:
    """Seconds from sending the action until the page had the data of its change."""
    times = [
        loaded
        for changed, came, loaded in page.shown
        if changed == action.team.id and came >= action.sent
    ]
    return min(times) - action.sent if times else float("inf")


async def run(base_url: str, days: int, think: float) -> int:
    # Every page holds a stream open, and the loads need connections of their own.
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
    async with httpx.AsyncClient(base_url=base_url, timeout=60, limits=limits) as client:
        session_id, facilitator, teams = await set_up(client)
        pages = [facilitator, *(player for team in teams for player in team.players)]
        tasks: list[asyncio.Task[None]] = []
        for page in pages:
            tasks.append(asyncio.create_task(follow(client, session_id, page)))
            tasks.append(asyncio.create_task(load_changes(client, page)))
            tasks.append(asyncio.create_task(safety_check(client, page)))
        await asyncio.wait_for(asyncio.gather(*(p.connected.wait() for p in pages)), timeout=120)
        await asyncio.sleep(3)

        played = await asyncio.gather(
            *(play(client, team, facilitator, days, think) for team in teams)
        )
        await asyncio.sleep(SETTLE_SECONDS)  # the last changes reach every page
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await client.post(f"/sessions/{session_id}/finish", headers=facilitator.headers)

    actions = [action for team_actions in played for action in team_actions]
    print(f"{len(pages)} pages, {len(actions)} actions, {days} days")
    answers = report("answer to the action", [a.answered - a.sent for a in actions])
    mates = [shown_after(mate, a) for a in actions for mate in a.team.players[1:]]
    boards = report("new board at a team mate", mates)
    dashboard = report(
        "new dashboard at the facilitator", [shown_after(facilitator, a) for a in actions]
    )
    print(f"targets (p95): answer {ANSWER_TARGET_SECONDS} s, new data {TARGET_SECONDS} s")
    if answers > ANSWER_TARGET_SECONDS:
        print("NFR-02 is missed")
    return 0 if max(boards, dashboard) <= TARGET_SECONDS else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=(__doc__ or "Load test").splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000/v1")
    parser.add_argument("--days", type=int, default=3, help="days every team plays (default 3)")
    parser.add_argument(
        "--think", type=float, default=4.0, help="seconds between two actions of a team"
    )
    arguments = parser.parse_args()
    sys.exit(asyncio.run(run(arguments.base_url, arguments.days, arguments.think)))
