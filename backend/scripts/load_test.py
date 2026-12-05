"""Load test of the live updates (NFR: a change reaches all clients within 2 s, p95, 36 users).

The script registers a throw-away facilitator, creates a session with 6 teams of 6 players
(36 users), starts the game, and lets every player poll its team's version once a second, as the
frontend does. Then one player per team rolls the three dice and spends points, one change at a
time; for every change it measures how long it takes until each team mate's poll sees the new
version. It prints p50, p95 and the maximum, and exits with 1 when p95 is above 2 s.

    uv run python scripts/load_test.py --base-url https://agilesim.onrender.com/api/v1

Run it against a test deployment or locally (http://localhost:8000/v1): it creates real data.
"""

import argparse
import asyncio
import secrets
import statistics
import sys
import time
import uuid
from typing import Any

import httpx

TEAMS = 6
PLAYERS_PER_TEAM = 6
POLL_SECONDS = 1.0
TARGET_SECONDS = 2.0
STAGES = ("analysis", "development", "testing")


async def poll(client: httpx.AsyncClient, url: str, token: str, seen: dict, stop: asyncio.Event):
    """Poll the team's version like the frontend and note when each version is first seen."""
    headers = {"Authorization": f"Bearer {token}"}
    while not stop.is_set():
        response = await client.get(url, headers=headers)
        if response.status_code == 200:
            seen.setdefault(response.json()["version"], time.monotonic())
        await asyncio.sleep(POLL_SECONDS)


async def run(base_url: str) -> int:
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as client:
        email = f"load-{secrets.token_hex(4)}@example.com"
        password = secrets.token_urlsafe(16)
        registered = await client.post(
            "/auth/register",
            json={"email": email, "display_name": "Load test", "password": password},
        )
        registered.raise_for_status()
        facilitator = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        session = (
            await client.post("/sessions", json={"name": "Load test"}, headers=facilitator)
        ).json()
        teams = []
        for number in range(TEAMS):
            team = await client.post(
                f"/sessions/{session['id']}/teams",
                json={"name": f"Team {number + 1}"},
                headers=facilitator,
            )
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
                players.append(joined.json()["access_token"])
            teams.append((team.json()["id"], players))
        (
            await client.post(f"/sessions/{session['id']}/start", headers=facilitator)
        ).raise_for_status()

        stop = asyncio.Event()
        seen: dict[tuple[str, int], dict] = {}
        pollers = []
        for team_id, players in teams:
            for index, token in enumerate(players):
                seen[(team_id, index)] = {}
                url = f"/teams/{team_id}/version"
                pollers.append(
                    asyncio.create_task(poll(client, url, token, seen[(team_id, index)], stop))
                )
        await asyncio.sleep(3)  # every poller has its first version

        delays: list[float] = []
        for team_id, players in teams:
            mover = {"Authorization": f"Bearer {players[0]}"}
            board = (await client.get(f"/teams/{team_id}/board", headers=mover)).json()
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
                done = time.monotonic()
                await client.post(f"/teams/{team_id}/{path}", json=body, headers=mover)
                version = (await client.get(f"/teams/{team_id}/version", headers=mover)).json()
                await asyncio.sleep(TARGET_SECONDS + POLL_SECONDS)
                for index in range(1, len(players)):
                    first_seen = seen[(team_id, index)].get(version["version"])
                    delays.append(first_seen - done if first_seen else float("inf"))
        stop.set()
        await asyncio.gather(*pollers)

    finite = sorted(delays)
    p95 = finite[int(len(finite) * 0.95) - 1]
    print(f"users: {TEAMS * PLAYERS_PER_TEAM}, changes: {len(delays) // (PLAYERS_PER_TEAM - 1)}")
    print(
        f"delay until a team mate sees a change: p50 {statistics.median(finite):.2f} s, "
        f"p95 {p95:.2f} s, max {finite[-1]:.2f} s (target p95 <= {TARGET_SECONDS} s)"
    )
    return 0 if p95 <= TARGET_SECONDS else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=(__doc__ or "Load test").splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000/v1")
    sys.exit(asyncio.run(run(parser.parse_args().base_url)))
