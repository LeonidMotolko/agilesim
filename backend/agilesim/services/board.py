"""Pieces of the board shared by the game and the event services."""

import uuid
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from agilesim.db.enums import CardColumnState, StageKind
from agilesim.db.models import Card, GameEvent, GameSession, ScenarioCard, ScenarioStage, Team
from agilesim.repositories.game import GameRepository
from agilesim.rules.startup_flow import StageInfo


@dataclass(slots=True)
class Layout:
    """The board columns of a session's scenario, with the WIP limits that apply to it."""

    by_id: dict[uuid.UUID, ScenarioStage]
    by_code: dict[str, ScenarioStage]
    limits: dict[uuid.UUID, int | None]

    def info(self, stage: ScenarioStage) -> StageInfo:
        return StageInfo(
            code=stage.code,
            name=stage.name,
            kind=stage.kind,
            position=stage.position,
            wip_limit=self.limits.get(stage.id),
        )

    def next_after(self, stage: ScenarioStage) -> ScenarioStage | None:
        following = [s for s in self.by_id.values() if s.position == stage.position + 1]
        return following[0] if following else None

    def work_stages(self) -> list[ScenarioStage]:
        stages = [s for s in self.by_id.values() if s.kind is StageKind.WORK]
        return sorted(stages, key=lambda s: s.position)


def build_layout(repo: GameRepository, game: GameSession) -> Layout:
    stages = repo.stages(game.scenario_id)
    overrides = repo.stage_limits(game.id)
    limits = {s.id: overrides.get(s.id, s.default_wip_limit) for s in stages}
    return Layout(
        by_id={s.id: s for s in stages}, by_code={s.code: s for s in stages}, limits=limits
    )


class TeamToday:
    """What a team's board shows about its day, each part read once and only when it is needed."""

    def __init__(self, repo: GameRepository, team: Team) -> None:
        self._repo = repo
        self._team = team

    @cached_property
    def cards(self) -> list[tuple[Card, ScenarioCard]]:
        return self._repo.cards_with_scenario(self._team.id)

    @cached_property
    def squares(self) -> dict[uuid.UUID, dict[uuid.UUID, int]]:
        """Card id -> stage id -> work squares left."""
        return self._repo.squares_left_by_card(self._team.id)

    @cached_property
    def entered(self) -> set[uuid.UUID]:
        """The cards that entered their stage today."""
        return self._repo.entered_on_day(self._team.id, self._team.current_day)

    @cached_property
    def rolls(self) -> dict[uuid.UUID, int]:
        """Stage id -> the face of today's die."""
        return self._repo.rolls_on_day(self._team.id, self._team.current_day)

    @cached_property
    def spent(self) -> dict[uuid.UUID, int]:
        """Stage id -> the points of today's die already spent."""
        return self._repo.points_spent_on_day(self._team.id, self._team.current_day)

    @cached_property
    def rules(self) -> list[GameEvent]:
        """The applied events that change today's dice."""
        return self._repo.day_rules(self._team.id, self._team.current_day)


def log_move(
    repo: GameRepository,
    card: Card,
    day: int,
    target: ScenarioStage,
    state: CardColumnState | None,
    **fields: Any,
) -> None:
    """Append a movement; the database trigger updates the card, which is then reloaded."""
    values: dict[str, Any] = {
        "team_id": card.team_id,
        "card_id": card.id,
        "day": day,
        "from_stage_id": card.stage_id,
        "from_state": card.stage_state,
        "to_stage_id": target.id,
        "to_state": state,
        "request_id": uuid.uuid4(),
    } | fields
    repo.add_movement(**values)
    repo.refresh(card)
