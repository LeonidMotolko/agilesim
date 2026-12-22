"""Data access for the retrospectives of the teams (0020)."""

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.db.models import Team, TeamRetrospective


class RetroRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_for_team(self, team_id: uuid.UUID) -> list[TeamRetrospective]:
        """Every retrospective of a team, oldest first."""
        return list(
            self._session.scalars(
                sa.select(TeamRetrospective)
                .where(TeamRetrospective.team_id == team_id)
                .order_by(TeamRetrospective.number)
            )
        )

    def open_for_team(self, team_id: uuid.UUID) -> TeamRetrospective | None:
        """The retrospective the team is in now (at most one, by a partial unique index)."""
        return self._session.scalars(
            sa.select(TeamRetrospective).where(
                TeamRetrospective.team_id == team_id, TeamRetrospective.ended_at.is_(None)
            )
        ).one_or_none()

    def open_teams(self, session_id: uuid.UUID) -> set[uuid.UUID]:
        """The teams of a session that are in a retrospective now."""
        return set(
            self._session.scalars(
                sa.select(TeamRetrospective.team_id)
                .join(Team, Team.id == TeamRetrospective.team_id)
                .where(Team.session_id == session_id, TeamRetrospective.ended_at.is_(None))
            )
        )

    def list_for_session(self, session_id: uuid.UUID) -> list[tuple[TeamRetrospective, str]]:
        """The retrospectives of a session with the names of their teams: the newest of a team
        first, the teams in the order they were created."""
        rows = self._session.execute(
            sa.select(TeamRetrospective, Team.name)
            .join(Team, Team.id == TeamRetrospective.team_id)
            .where(Team.session_id == session_id)
            .order_by(Team.created_at, Team.name, TeamRetrospective.number.desc())
        )
        return [(row[0], row[1]) for row in rows]

    def add(self, retro: TeamRetrospective) -> TeamRetrospective:
        self._session.add(retro)
        self._session.flush()
        return retro

    def end_open(self, team_ids: list[uuid.UUID], now: datetime) -> None:
        """End the open retrospectives of these teams (the end of the game)."""
        for retro in self._session.scalars(
            sa.select(TeamRetrospective).where(
                TeamRetrospective.team_id.in_(team_ids), TeamRetrospective.ended_at.is_(None)
            )
        ):
            retro.ended_at = max(now, retro.started_at)
        self._session.flush()
