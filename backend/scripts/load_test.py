"""Load test of the live updates (K3, NFR-01: a change reaches all clients in 2 s, p95, 36 users).

The script registers a throw-away facilitator, creates a session with 6 teams of 6 players
(36 users) and starts the game. Every player then follows its team like the frontend does:

* ``--mode sse`` (default): one event stream per player (``GET /sessions/{id}/live``); on every
  ``ready``, ``change`` or ``resync`` event the player checks its team's version at once, and
  checks it every 15 s anyway as a safety net;
* ``--mode poll``: the version check once a second (the frontend without a stream).

One player per team rolls the three dice and spends points, one change at a time. For every
change the script measures, for each team mate, how long it takes from sending the action until
the mate's version check returns the new version (what the page needs to reload), and in SSE
mode also until the ``change`` event arrives, and how long that event came after the action's
response. It prints p50, p95 and the maximum, and exits with 1 when the p95 of the version is
above 2 s.

    uv run python scripts/load_test.py --base-url https://agilesim.onrender.com/api/v1
    uv run python scripts/load_test.py --base-url http://localhost:8080/api/v1 --mode poll

Run it against a test deployment or locally (Compose: http://localhost:8080/api/v1 through
nginx, or http://localhost:8000/v1 straight to the API): it creates real data. Behind a proxy
the SSE mode also checks that the proxy passes the stream on unbuffered: a buffering proxy shows
up as event delays of many seconds.
"""

import argparse
import asyncio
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
POLL_SECONDS = 1.0
SAFETY_POLL_SECONDS = 15.0
TARGET_SECONDS = 2.0
STAGES = ("analysis", "development", "testing")
WAKE_EVENTS = ("ready", "change", "resync")


@dataclass
class Player:
    team_id: str
    token: str
    # version -> when this player's version check first returned it
    seen: dict[str, float] = field(default_factory=dict)
    # when a "change" event arrived on the player's stream
    changes: list[float] = field(default_factory=list)
    connected: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


async def check_version(client: httpx.AsyncClient, player: Player) -> None:
    response = await client.get(f"/teams/{player.team_id}/version", headers=player.headers)
    if response.status_code == 200:
        player.seen.setdefault(response.json()["version"], time.monotonic())


async def poll(client: httpx.AsyncClient, player: Player, seconds: float) -> None:
    """The periodic version check; runs until cancelled."""
    while True:
        await check_version(client, player)
        await asyncio.sleep(seconds)


async def read_events(response: httpx.Response, on_event: Callable[[str], Awaitable[None]]) -> None:
    """Calls ``on_event`` with the name of every event of an SSE body (comments skipped)."""
    name: str | None = None
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            name = line.removeprefix("event:").strip()
        elif line == "" and name is not None:
            await on_event(name)
            name = None


async def follow(client: httpx.AsyncClient, session_id: str, player: Player) -> None:
    """The player's event stream, reconnected when it ends; runs until cancelled."""

    async def on_event(name: str) -> None:
        if name == "change":
            player.changes.append(time.monotonic())
        if name == "ready":
            player.connected.set()
        if name in WAKE_EVENTS:
            await check_version(client, player)

    url = f"/sessions/{session_id}/live"
    while True:
        try:
            async with client.stream(
                "GET", url, headers=player.headers, timeout=httpx.Timeout(30, read=None)
            ) as response:
                response.raise_for_status()
                await read_events(response, on_event)
        except httpx.HTTPError as error:
            print(f"stream of a player of {player.team_id}: {error!r}", file=sys.stderr)
            await asyncio.sleep(1)


def percentiles(values: list[float]) -> tuple[float, float, float]:
    ordered = sorted(values)
    p95 = ordered[max(int(len(ordered) * 0.95) - 1, 0)]
    return statistics.median(ordered), p95, ordered[-1]


def report(label: str, values: list[float]) -> float:
    p50, p95, worst = percentiles(values)
    print(f"{label}: p50 {p50:.2f} s, p95 {p95:.2f} s, max {worst:.2f} s")
    return p95


async def set_up(client: httpx.AsyncClient) -> tuple[str, dict[str, str], list[list[Player]]]:
    """A started session with TEAMS teams of PLAYERS_PER_TEAM players."""
    email = f"load-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(16)
    registered = await client.post(
        "/auth/register",
        json={"email": email, "display_name": "Load test", "password": password},
    )
    registered.raise_for_status()
    facilitator = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    session = (
        await client.post(
            "/sessions", json={"name": "Load test", "retro_after_day": None}, headers=facilitator
        )
    ).json()
    teams: list[list[Player]] = []
    for number in range(TEAMS):
        team = await client.post(
            f"/sessions/{session['id']}/teams",
            json={"name": f"Team {number + 1}"},
            headers=facilitator,
        )
        team.raise_for_status()
        players = []
        for player in range(PLAYERS_PER_TEAM):
            joined = await client.post(
                "/join",
                json={
                    "join_code": session["join_code"],
                    "display_name": f"P{number + 1}-{player + 1}",
                    "team_id": team.json()["id"],
                    "consent": True,
                },
            )
            joined.raise_for_status()
            players.append(Player(team.json()["id"], joined.json()["access_token"]))
        teams.append(players)
    started = await client.post(f"/sessions/{session['id']}/start", headers=facilitator)
    started.raise_for_status()
    return session["id"], facilitator, teams


async def run(base_url: str, mode: str) -> int:
    # Every player holds a stream open, and the checks need connections of their own.
    limits = httpx.Limits(max_connections=200, max_keepalive_connections=100)
    async with httpx.AsyncClient(base_url=base_url, timeout=30, limits=limits) as client:
        session_id, _, teams = await set_up(client)
        everybody = [player for players in teams for player in players]

        followers: list[asyncio.Task[None]] = []
        for player in everybody:
            if mode == "sse":
                followers.append(asyncio.create_task(follow(client, session_id, player)))
                followers.append(asyncio.create_task(poll(client, player, SAFETY_POLL_SECONDS)))
            else:
                followers.append(asyncio.create_task(poll(client, player, POLL_SECONDS)))
        if mode == "sse":
            await asyncio.wait_for(
                asyncio.gather(*(player.connected.wait() for player in everybody)), timeout=60
            )
        await asyncio.sleep(3)  # every player has its first version

        version_delays: list[float] = []
        event_delays: list[float] = []
        after_response: list[float] = []
        for players in teams:
            mover, mates = players[0], players[1:]
            board = (
                await client.get(f"/teams/{mover.team_id}/board", headers=mover.headers)
            ).json()
            actions: list[tuple[str, dict[str, Any]]] = [
                ("dice", {"stage": stage}) for stage in STAGES
            ]
            card = next(c for c in board["cards"] if c["stage"] == "analysis")
            actions.append(
                (
                    "spend",
                    {
                        "card_id": card["id"],
                        "source_stage": "analysis",
                        "points": 1,
                        "request_id": str(uuid.uuid4()),
                    },
                )
            )
            for path, body in actions:
                sent = time.monotonic()
                await client.post(
                    f"/teams/{mover.team_id}/{path}", json=body, headers=mover.headers
                )
                answered = time.monotonic()
                version = (
                    await client.get(f"/teams/{mover.team_id}/version", headers=mover.headers)
                ).json()["version"]
                await asyncio.sleep(TARGET_SECONDS + POLL_SECONDS)
                for mate in mates:
                    first_seen = mate.seen.get(version)
                    version_delays.append(first_seen - sent if first_seen else float("inf"))
                    if mode == "sse":
                        event = next((t for t in mate.changes if t >= sent), None)
                        event_delays.append(event - sent if event else float("inf"))
                        after_response.append(max(event - answered, 0.0) if event else float("inf"))

        for task in followers:
            task.cancel()
        await asyncio.gather(*followers, return_exceptions=True)

    print(
        f"mode: {mode}, users: {len(everybody)}, "
        f"changes: {len(version_delays) // (PLAYERS_PER_TEAM - 1)}"
    )
    if mode == "sse":
        report("change event at a team mate, from sending the action", event_delays)
        report("change event at a team mate, after the action's response", after_response)
    p95 = report("new version seen by a team mate, from sending the action", version_delays)
    print(f"target: p95 <= {TARGET_SECONDS} s")
    return 0 if p95 <= TARGET_SECONDS else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=(__doc__ or "Load test").splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000/v1")
    parser.add_argument(
        "--mode",
        choices=("sse", "poll"),
        default="sse",
        help="sse: event streams with a 15 s safety check (default); poll: a check every second",
    )
    arguments = parser.parse_args()
    sys.exit(asyncio.run(run(arguments.base_url, arguments.mode)))
