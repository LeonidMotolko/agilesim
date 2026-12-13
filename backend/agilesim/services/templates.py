"""Copies of scenario templates: a new template version (US-28) and a session's own card list.

A template is never changed in place. The administrator's edit is saved as the next version
(``AdminService.edit_template``), and every new Startup Flow session gets a private copy of the
latest version (0017), so the facilitator can edit the cards of her session without touching the
template or any other session. Both copy the same five tables the same way.
"""

import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.db.base import Base
from agilesim.db.models import (
    Scenario,
    ScenarioCard,
    ScenarioCardWork,
    ScenarioEvent,
    ScenarioStage,
)


def copy_row[T: Base](row: T, **changes: Any) -> T:
    """A new row with the column values of ``row`` (a new id, a fresh created_at) and changes."""
    values = {
        column.key: getattr(row, column.key)
        for column in sa.inspect(type(row)).column_attrs
        if column.key != "created_at"
    }
    if "id" in values:
        values["id"] = uuid.uuid4()
    values.update(changes)
    return type(row)(**values)


def copy_scenario(
    session: Session,
    source: Scenario,
    *,
    card_changes: dict[int, dict[str, Any]] | None = None,
    event_changes: dict[str, dict[str, Any]] | None = None,
    **scenario_changes: Any,
) -> Scenario:
    """Copy a scenario with its stages, cards, work squares and event cards; flushed, not
    committed.

    ``card_changes`` maps a card number to new column values, ``event_changes`` an event code;
    ``scenario_changes`` change the scenario row (version and name, or the owning session).
    """
    card_changes = card_changes or {}
    event_changes = event_changes or {}
    scenario = copy_row(source, **scenario_changes)
    session.add(scenario)
    session.flush()
    stage_ids: dict[uuid.UUID, uuid.UUID] = {}
    for stage in session.scalars(
        sa.select(ScenarioStage).where(ScenarioStage.scenario_id == source.id)
    ).all():
        new_stage = copy_row(stage, scenario_id=scenario.id)
        stage_ids[stage.id] = new_stage.id
        session.add(new_stage)
    card_ids: dict[uuid.UUID, uuid.UUID] = {}
    for card in session.scalars(
        sa.select(ScenarioCard).where(ScenarioCard.scenario_id == source.id)
    ).all():
        new_card = copy_row(card, scenario_id=scenario.id, **card_changes.get(card.number, {}))
        card_ids[card.id] = new_card.id
        session.add(new_card)
    for event in session.scalars(
        sa.select(ScenarioEvent).where(ScenarioEvent.scenario_id == source.id)
    ).all():
        session.add(copy_row(event, scenario_id=scenario.id, **event_changes.get(event.code, {})))
    session.flush()
    for row in session.scalars(
        sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_id == source.id)
    ).all():
        session.add(
            copy_row(
                row,
                scenario_id=scenario.id,
                scenario_card_id=card_ids[row.scenario_card_id],
                stage_id=stage_ids[row.stage_id],
            )
        )
    session.flush()
    return scenario
