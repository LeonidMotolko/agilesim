"""The retrospective of a team (US-22, UC-01 step 8a; 0020).

Every team plays at its own pace, so every team has its own retrospective. It starts by itself
when the team closes the day set for the session (day 4 in the scenario), or at any moment when
the facilitator starts it. While it runs the team can look at its board and its numbers, but it
cannot roll, spend, move or close the day; the other teams play on. Its timer is advisory: only
the facilitator ends a retrospective (the end of the game ends it too). It never touches the WIP
limits: switching them on is a decision of the facilitator and the teams.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError
from agilesim.db.enums import ScenarioKind, SessionStatus
from agilesim.db.models import GameSession, Team, TeamRetrospective
from agilesim.repositories.game import GameRepository
from agilesim.repositories.retro import RetroRepository
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.schemas.retro import RetroOut

RETRO_RUNNING = "Your team is in its retrospective: the game goes on when the facilitator ends it"


def roi(money: Any, points: int) -> float | None:
    """Money per dice point (US-20), rounded to cents; None before any point is spent."""
    if not points:
        return None
    return round(float(money) / points, 2)


class RetroService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._retros = RetroRepository(session)
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._repo = GameRepository(session)

    # ------------------------------------------------------------------ facilitator use cases

    def start(self, team_id: uuid.UUID, facilitator_id: uuid.UUID, minutes: int | None) -> RetroOut:
        """Start the retrospective of one team now, on any day; ``minutes`` None: the length set
        for the session. It looks back up to the team's current day."""
        team, game = self._locked(team_id, facilitator_id)
        if game.kind == ScenarioKind.SCRUM:
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.paused:
            raise ConflictError("Game paused")
        if team.finished_at is not None:
            raise ConflictError(f"{team.name} has finished the game")
        if self._retros.open_for_team(team.id) is not None:
            raise ConflictError(f"{team.name} is already in a retrospective")
        retro = self._open(team, team.current_day, minutes or game.retro_minutes, automatic=False)
        self._session.commit()
        return self.out(retro, team.name)

    def end(self, team_id: uuid.UUID, facilitator_id: uuid.UUID) -> RetroOut:
        """End the team's retrospective: the team plays on."""
        team, _ = self._locked(team_id, facilitator_id)
        retro = self._retros.open_for_team(team.id)
        if retro is None:
            raise ConflictError(f"{team.name} is not in a retrospective")
        retro.ended_at = max(datetime.now(UTC), retro.started_at)
        self._session.commit()
        return self.out(retro, team.name)

    def list_for_session(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[RetroOut]:
        """Every retrospective of the session with its numbers, the newest of a team first."""
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return [self.out(retro, name) for retro, name in self._retros.list_for_session(game.id)]

    # ------------------------------------------------------------------ used by the game

    def start_after_day(self, team: Team, game: GameSession, closed_day: int) -> bool:
        """Start the automatic retrospective when ``closed_day`` is the day set for the session.

        Not when the facilitator already held one on that day. The caller holds the lock on the
        team and commits."""
        if game.retro_after_day != closed_day:
            return False
        if any(retro.after_day == closed_day for retro in self._retros.list_for_team(team.id)):
            return False
        self._open(team, closed_day, game.retro_minutes, automatic=True)
        return True

    def current(self, team: Team) -> RetroOut | None:
        """The retrospective the team is in now, with its numbers."""
        retro = self._retros.open_for_team(team.id)
        return self.out(retro, team.name) if retro is not None else None

    def running_teams(self, session_id: uuid.UUID) -> set[uuid.UUID]:
        return self._retros.open_teams(session_id)

    def running(self, team_id: uuid.UUID) -> bool:
        return self._retros.open_for_team(team_id) is not None

    def end_all(self, teams: list[Team], now: datetime) -> None:
        self._retros.end_open([team.id for team in teams], now)

    def out(self, retro: TeamRetrospective, team_name: str) -> RetroOut:
        row = self._repo.round_summary(retro.team_id, retro.first_day, retro.after_day)
        return RetroOut(
            id=retro.id,
            team_id=retro.team_id,
            team_name=team_name,
            number=retro.number,
            first_day=retro.first_day,
            after_day=retro.after_day,
            minutes=retro.minutes,
            automatic=retro.automatic,
            started_at=retro.started_at,
            ended_at=retro.ended_at,
            seconds_left=retro.seconds_left,
            done_cards=int(row["done_cards"]),
            stuck_cards=int(row["stuck_cards"]),
            money_earned=float(row["money_earned"]),
            points_spent=int(row["points_spent"]),
            roi=roi(row["money_earned"], int(row["points_spent"])),
        )

    # ------------------------------------------------------------------ helpers

    def _open(
        self, team: Team, after_day: int, minutes: int, *, automatic: bool
    ) -> TeamRetrospective:
        """A new retrospective: it looks back on the days since the previous one (at least on
        ``after_day`` itself)."""
        earlier = self._retros.list_for_team(team.id)
        last = earlier[-1] if earlier else None
        return self._retros.add(
            TeamRetrospective(
                team_id=team.id,
                number=last.number + 1 if last else 1,
                first_day=min(last.after_day + 1, after_day) if last else 1,
                after_day=after_day,
                minutes=minutes,
                automatic=automatic,
            )
        )

    def _locked(self, team_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[Team, GameSession]:
        """The team and its session, both locked in the order of a closed day (session, team), so
        a retrospective never starts in the middle of a roll, a spend or a day change."""
        found = self._teams.get(team_id)
        game = self._games.get_for_update(found.session_id) if found is not None else None
        team = self._teams.get_for_update(team_id) if game is not None else None
        if team is None or game is None:
            raise NotFoundError("Team not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return team, game
