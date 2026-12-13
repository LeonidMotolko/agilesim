"""Data access for the events of a session and the teams they hit."""

import uuid
from collections.abc import Iterable
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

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
