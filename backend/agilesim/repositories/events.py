"""Data access for the events of a session and the teams they hit."""

import uuid
from collections.abc import Iterable
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session, aliased

from agilesim.db.enums import EventStatus
from agilesim.db.models import GameEvent, GameEventTeam, ScenarioEvent


class EventRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def library(self, scenario_id: uuid.UUID) -> list[ScenarioEvent]:
        """The scenario's event cards, in the order the scenario suggests them (0017)."""
        return list(
            self._session.scalars(
                sa.select(ScenarioEvent)
                .where(ScenarioEvent.scenario_id == scenario_id)
                .order_by(ScenarioEvent.day, ScenarioEvent.code)
            )
        )

    def library_event(self, scenario_id: uuid.UUID, code: str) -> ScenarioEvent | None:
        return self._session.scalars(
            sa.select(ScenarioEvent).where(
                ScenarioEvent.scenario_id == scenario_id, ScenarioEvent.code == code
            )
        ).one_or_none()

    def add(self, **fields: Any) -> GameEvent:
        event = GameEvent(**fields)
        self._session.add(event)
        self._session.flush()
        return event

    def list_for_session(
        self, session_id: uuid.UUID
    ) -> list[tuple[GameEvent, ScenarioEvent | None]]:
        rows = self._session.execute(
            sa.select(GameEvent, ScenarioEvent)
            .outerjoin(ScenarioEvent, ScenarioEvent.id == GameEvent.scenario_event_id)
            .where(GameEvent.session_id == session_id)
            .order_by(GameEvent.day, GameEvent.created_at, GameEvent.title)
        )
        return [(event, template) for event, template in rows]

    def get(
        self, session_id: uuid.UUID, event_id: uuid.UUID
    ) -> tuple[GameEvent, ScenarioEvent | None] | None:
        row = self._session.execute(
            sa.select(GameEvent, ScenarioEvent)
            .outerjoin(ScenarioEvent, ScenarioEvent.id == GameEvent.scenario_event_id)
            .where(GameEvent.session_id == session_id, GameEvent.id == event_id)
            .with_for_update(of=GameEvent)
        ).first()
        return (row[0], row[1]) if row else None

    def due(
        self, session_id: uuid.UUID, team_id: uuid.UUID, day: int
    ) -> list[tuple[GameEvent, ScenarioEvent | None]]:
        """The planned events that hit the team on ``day``, in the order they were planned: those
        for all teams and those that name it, unless it was hit or skipped already."""
        target = aliased(GameEventTeam)
        rows = self._session.execute(
            sa.select(GameEvent, ScenarioEvent)
            .outerjoin(ScenarioEvent, ScenarioEvent.id == GameEvent.scenario_event_id)
            .outerjoin(target, sa.and_(target.event_id == GameEvent.id, target.team_id == team_id))
            .where(
                GameEvent.session_id == session_id,
                GameEvent.planned.is_(True),
                GameEvent.planned_day == day,
                GameEvent.status.in_([EventStatus.CONFIRMED, EventStatus.APPLIED]),
                sa.or_(GameEvent.for_all_teams.is_(True), target.team_id.is_not(None)),
                target.day.is_(None),
                target.skipped_reason.is_(None),
            )
            .order_by(GameEvent.created_at, GameEvent.id)
        )
        return [(event, template) for event, template in rows]

    # ------------------------------------------------------------------ the teams an event hits

    def targets(self, event_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[GameEventTeam]]:
        """The teams of each event (with the team's day once the event is applied)."""
        ids = list(event_ids)
        found: dict[uuid.UUID, list[GameEventTeam]] = {event_id: [] for event_id in ids}
        if not ids:
            return found
        for target in self._session.scalars(
            sa.select(GameEventTeam).where(GameEventTeam.event_id.in_(ids))
        ):
            found[target.event_id].append(target)
        return found

    def add_target(
        self, event: GameEvent, team_id: uuid.UUID, day: int | None = None
    ) -> GameEventTeam:
        target = GameEventTeam(
            event_id=event.id, team_id=team_id, session_id=event.session_id, day=day
        )
        self._session.add(target)
        self._session.flush()
        return target
