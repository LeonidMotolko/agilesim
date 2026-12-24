"""The card list of a Startup Flow session, written by the facilitator (0017).

Every session created since 0017 plays on its own copy of the template (``SessionService.create``),
so its cards can change without touching the template or another session. In the lobby the
facilitator adds, edits and removes cards (also the cards the AI proposed and she accepted);
while the game runs she can add a card, which appears at once on the boards of the teams she
chooses. Changing or removing a card once the game runs would change boards and money that are
already played: the database refuses it too (trigger ``guard_card_list``).
"""

import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.core.constants import (
    CARD_NUMBER_START,
    STAGE_ANALYSIS,
    STAGE_BACKLOG,
    WORK_STAGES,
)
from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError
from agilesim.db.enums import CardColumnState, SessionStatus
from agilesim.db.models import (
    GameSession,
    Scenario,
    ScenarioCard,
    ScenarioCardWork,
    ScenarioStage,
    Team,
)
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.schemas.cards import (
    CardBody,
    CardBulkCreate,
    CardCreate,
    CardWorkOut,
    SessionCardOut,
)
from agilesim.services.board import log_move

OLD_SESSION = "This session was created before card editing; create a new session"
LOBBY_ONLY = "Cards can be changed or removed only in the lobby"


class CardService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._repo = GameRepository(session)

    # ------------------------------------------------------------------ reading

    def list_cards(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[SessionCardOut]:
        """The cards of the session, by number (a session from before 0017 shows the shared
        template version it plays on, read only)."""
        game = self._owned(session_id, facilitator_id)
        stages = self._stage_codes(game.scenario_id)
        work = self._work(game.scenario_id, stages)
        cards = self._session.scalars(
            sa.select(ScenarioCard)
            .where(ScenarioCard.scenario_id == game.scenario_id)
            .order_by(ScenarioCard.number)
        )
        return [self._out(card, work.get(card.id, {})) for card in cards]

    # ------------------------------------------------------------------ writing

    def add(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: CardCreate
    ) -> SessionCardOut:
        """Add a card: in the lobby to the backlog list; while the game runs also to the boards
        of the chosen teams (default: every team still playing), in the backlog or in Analysis
        in progress (then it entered Analysis today)."""
        game, scenario = self._own_list(session_id, facilitator_id)
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")
        teams: list[Team] = []
        if game.status is SessionStatus.RUNNING:
            teams = self._chosen_teams(game, body.team_ids)
        card = self._insert(scenario, body, added_during_game=bool(teams))
        if teams:
            stages = {stage.code: stage for stage in self._repo.stages(scenario.id)}
            work = [
                row
                for row in self._repo.scenario_work(scenario.id)
                if row.scenario_card_id == card.id
            ]
            analysis = stages[STAGE_ANALYSIS]
            for team in teams:
                self._repo.add_cards(team.id, [card], work, stages[STAGE_BACKLOG].id)
                if body.column != STAGE_ANALYSIS:
                    continue
                found = next(
                    c for c, sc in self._repo.cards_with_scenario(team.id) if sc.id == card.id
                )
                state = (
                    CardColumnState.IN_PROGRESS
                    if self._repo.squares_left(found.id).get(analysis.id)
                    else CardColumnState.READY
                )
                log_move(
                    self._repo,
                    found,
                    max(team.current_day, 1),
                    analysis,
                    state,
                    actor_facilitator_id=facilitator_id,
                )
        self._session.commit()
        return self._card_out(card)

    def add_bulk(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: CardBulkCreate
    ) -> list[SessionCardOut]:
        """Save several cards to the backlog list at once (the accepted AI cards); lobby only."""
        game, scenario = self._own_list(session_id, facilitator_id)
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError("Several cards are added at once only in the lobby")
        cards = [self._insert(scenario, item, added_during_game=False) for item in body.cards]
        self._session.commit()
        return [self._card_out(card) for card in cards]

    def update(
        self,
        session_id: uuid.UUID,
        card_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        body: CardBody,
    ) -> SessionCardOut:
        game, scenario = self._own_list(session_id, facilitator_id)
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError(LOBBY_ONLY)
        card = self._card(scenario, card_id)
        card.title = body.title
        card.value = _money(body.value)
        stages = {stage.code: stage for stage in self._repo.stages(scenario.id)}
        current = {
            row.stage_id: row
            for row in self._session.scalars(
                sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_card_id == card.id)
            )
        }
        for code in WORK_STAGES:
            stage = stages.get(code)
            if stage is None:
                continue
            squares = getattr(body.work, code)
            row = current.get(stage.id)
            if squares and row is None:
                self._session.add(
                    ScenarioCardWork(
                        scenario_card_id=card.id,
                        stage_id=stage.id,
                        scenario_id=scenario.id,
                        squares=squares,
                    )
                )
            elif squares and row is not None:
                row.squares = squares
            elif row is not None:
                self._session.delete(row)
        self._session.commit()
        return self._card_out(card)

    def delete(self, session_id: uuid.UUID, card_id: uuid.UUID, facilitator_id: uuid.UUID) -> None:
        game, scenario = self._own_list(session_id, facilitator_id)
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError(LOBBY_ONLY)
        card = self._card(scenario, card_id)
        if card.is_emergency:
            raise ConflictError("The emergency card belongs to the Critical bug event")
        self._session.execute(sa.delete(ScenarioCard).where(ScenarioCard.id == card.id))
        self._session.commit()

    def delete_all(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> None:
        """Empty the list, so that the facilitator can write her own cards from scratch. The
        emergency card stays: it belongs to the Critical bug event and is not in the backlog."""
        game, scenario = self._own_list(session_id, facilitator_id)
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError(LOBBY_ONLY)
        self._session.execute(
            sa.delete(ScenarioCard).where(
                ScenarioCard.scenario_id == scenario.id, ScenarioCard.is_emergency.is_(False)
            )
        )
        self._session.commit()

    # ------------------------------------------------------------------ helpers

    def _owned(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        return game

    def _own_list(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> tuple[GameSession, Scenario]:
        """The session, locked (card numbers and the start of the game run one by one), and its
        private card list."""
        self._owned(session_id, facilitator_id)
        game = self._games.get_for_update(session_id)
        if game is None:  # cannot happen: it was just read
            raise NotFoundError("Session not found")
        scenario = self._games.get_scenario(game.scenario_id)
        if scenario is None or scenario.owner_session_id != game.id:
            raise ConflictError(OLD_SESSION)
        return game, scenario

    def _chosen_teams(self, game: GameSession, team_ids: list[uuid.UUID] | None) -> list[Team]:
        teams = self._teams.list_for_session(game.id)
        if team_ids is None:
            chosen = [team for team in teams if team.finished_at is None]
            if not chosen:
                raise ConflictError("Every team has finished the game")
            return chosen
        by_id = {team.id: team for team in teams}
        if not team_ids or any(team_id not in by_id for team_id in team_ids):
            raise NotFoundError("Team not found in this session")
        wanted = set(team_ids)
        chosen = [team for team in teams if team.id in wanted]
        finished = [team.name for team in chosen if team.finished_at is not None]
        if finished:
            verb = "has" if len(finished) == 1 else "have"
            raise ConflictError(f"{', '.join(finished)} {verb} finished the game")
        return chosen

    def _insert(
        self, scenario: Scenario, body: CardBody, *, added_during_game: bool
    ) -> ScenarioCard:
        card = ScenarioCard(
            scenario_id=scenario.id,
            number=self._next_number(scenario.id),
            title=body.title,
            value=_money(body.value),
            is_emergency=False,
            added_during_game=added_during_game,
        )
        self._session.add(card)
        self._session.flush()
        for stage in self._repo.stages(scenario.id):
            squares = getattr(body.work, stage.code, 0) if stage.code in WORK_STAGES else 0
            if squares:
                self._session.add(
                    ScenarioCardWork(
                        scenario_card_id=card.id,
                        stage_id=stage.id,
                        scenario_id=scenario.id,
                        squares=squares,
                    )
                )
        self._session.flush()
        return card

    def _next_number(self, scenario_id: uuid.UUID) -> int:
        """The next free number after the backlog cards, from ID-101 on (the emergency card,
        ID-999 in the scenario, does not push the numbers up)."""
        rows = self._session.execute(
            sa.select(ScenarioCard.number, ScenarioCard.is_emergency).where(
                ScenarioCard.scenario_id == scenario_id
            )
        ).all()
        used = {number for number, _ in rows}
        number = max(
            CARD_NUMBER_START,
            max((number + 1 for number, emergency in rows if not emergency), default=0),
        )
        while number in used:
            number += 1
        return number

    def _card(self, scenario: Scenario, card_id: uuid.UUID) -> ScenarioCard:
        card = self._session.get(ScenarioCard, card_id)
        if card is None or card.scenario_id != scenario.id:
            raise NotFoundError("Card not found in this session")
        return card

    def _stage_codes(self, scenario_id: uuid.UUID) -> dict[uuid.UUID, str]:
        return {
            stage.id: stage.code
            for stage in self._session.scalars(
                sa.select(ScenarioStage).where(ScenarioStage.scenario_id == scenario_id)
            )
        }

    def _work(
        self, scenario_id: uuid.UUID, stages: dict[uuid.UUID, str]
    ) -> dict[uuid.UUID, dict[str, int]]:
        work: dict[uuid.UUID, dict[str, int]] = {}
        for row in self._session.scalars(
            sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_id == scenario_id)
        ):
            work.setdefault(row.scenario_card_id, {})[stages[row.stage_id]] = row.squares
        return work

    def _card_out(self, card: ScenarioCard) -> SessionCardOut:
        stages = self._stage_codes(card.scenario_id)
        rows = self._session.scalars(
            sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_card_id == card.id)
        )
        return self._out(card, {stages[row.stage_id]: row.squares for row in rows})

    @staticmethod
    def _out(card: ScenarioCard, work: dict[str, int]) -> SessionCardOut:
        return SessionCardOut(
            id=card.id,
            number=card.number,
            title=card.title,
            value=float(card.value),
            work=CardWorkOut(
                analysis=work.get("analysis", 0),
                development=work.get("development", 0),
                testing=work.get("testing", 0),
            ),
            is_emergency=card.is_emergency,
            added_during_game=card.added_during_game,
        )


def _money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))
