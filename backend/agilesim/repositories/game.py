"""Data access for the game state: cards, work squares, logs, WIP limits and metrics."""

import uuid
from typing import Any, NamedTuple

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.db.enums import AiDraftKind, AiDraftStatus, EventEffect, EventStatus, StageKind
from agilesim.db.models import (
    AiDraft,
    Card,
    CardMovement,
    CardWork,
    DiceRoll,
    GameEvent,
    GameEventTeam,
    GameSession,
    Participant,
    PointSpend,
    RefusedActionLog,
    ScenarioCard,
    ScenarioCardWork,
    ScenarioEvent,
    ScenarioStage,
    SessionStageLimit,
    Team,
)


class BoardCard(NamedTuple):
    """Where a card is, as the dashboard counts it."""

    stage_id: uuid.UUID
    is_blocked: bool
    is_emergency: bool


class GameRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------ catalogue

    def stages(self, scenario_id: uuid.UUID) -> list[ScenarioStage]:
        return list(
            self._session.scalars(
                sa.select(ScenarioStage)
                .where(ScenarioStage.scenario_id == scenario_id)
                .order_by(ScenarioStage.position)
            )
        )

    def playable_scenario_cards(self, scenario_id: uuid.UUID) -> list[ScenarioCard]:
        """Backlog cards of the scenario, most valuable first (not the emergency card)."""
        return list(
            self._session.scalars(
                sa.select(ScenarioCard)
                .where(
                    ScenarioCard.scenario_id == scenario_id, ScenarioCard.is_emergency.is_(False)
                )
                .order_by(ScenarioCard.value.desc(), ScenarioCard.number)
            )
        )

    def scenario_work(self, scenario_id: uuid.UUID) -> list[ScenarioCardWork]:
        return list(
            self._session.scalars(
                sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_id == scenario_id)
            )
        )

    # ------------------------------------------------------------------ cards

    def add_cards(
        self,
        team_id: uuid.UUID,
        scenario_cards: list[ScenarioCard],
        work: list[ScenarioCardWork],
        backlog_stage_id: uuid.UUID,
    ) -> None:
        """Give a team its own copy of every card, waiting in the backlog."""
        work_by_card: dict[uuid.UUID, list[ScenarioCardWork]] = {}
        for item in work:
            work_by_card.setdefault(item.scenario_card_id, []).append(item)
        for scenario_card in scenario_cards:
            card = Card(
                team_id=team_id, scenario_card_id=scenario_card.id, stage_id=backlog_stage_id
            )
            self._session.add(card)
            self._session.flush()
            for item in work_by_card.get(scenario_card.id, []):
                self._session.add(
                    CardWork(card_id=card.id, stage_id=item.stage_id, squares_left=item.squares)
                )
        self._session.flush()

    def cards_with_scenario(self, team_id: uuid.UUID) -> list[tuple[Card, ScenarioCard]]:
        rows = self._session.execute(
            sa.select(Card, ScenarioCard)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .where(Card.team_id == team_id)
            .order_by(ScenarioCard.number)
        )
        return [(card, scenario_card) for card, scenario_card in rows]

    def get_card(
        self, team_id: uuid.UUID, card_id: uuid.UUID, *, lock: bool = False
    ) -> tuple[Card, ScenarioCard] | None:
        """One card with its scenario data; ``lock`` holds the card row until the commit."""
        query = (
            sa.select(Card, ScenarioCard)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .where(Card.team_id == team_id, Card.id == card_id)
        )
        if lock:
            query = query.with_for_update(of=Card)
        row = self._session.execute(query).first()
        return (row[0], row[1]) if row else None

    def squares_left(self, card_id: uuid.UUID) -> dict[uuid.UUID, int]:
        rows = self._session.execute(
            sa.select(CardWork.stage_id, CardWork.squares_left).where(CardWork.card_id == card_id)
        )
        return dict(rows.tuples().all())

    def squares_left_by_card(self, team_id: uuid.UUID) -> dict[uuid.UUID, dict[uuid.UUID, int]]:
        """``squares_left`` of every card of a team at once (one query for a board)."""
        rows = self._session.execute(
            sa.select(CardWork.card_id, CardWork.stage_id, CardWork.squares_left)
            .join(Card, Card.id == CardWork.card_id)
            .where(Card.team_id == team_id)
        )
        squares: dict[uuid.UUID, dict[uuid.UUID, int]] = {}
        for card_id, stage_id, left in rows:
            squares.setdefault(card_id, {})[stage_id] = left
        return squares

    def cards_by_team(self, session_id: uuid.UUID) -> dict[uuid.UUID, list[BoardCard]]:
        """Where every card of a session's teams is (one query for the dashboard)."""
        rows = self._session.execute(
            sa.select(Card.team_id, Card.stage_id, Card.is_blocked, ScenarioCard.is_emergency)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .join(Team, Team.id == Card.team_id)
            .where(Team.session_id == session_id)
        )
        teams: dict[uuid.UUID, list[BoardCard]] = {}
        for team_id, stage_id, blocked, emergency in rows:
            teams.setdefault(team_id, []).append(BoardCard(stage_id, blocked, emergency))
        return teams

    def squares_total(self, scenario_card_id: uuid.UUID) -> dict[uuid.UUID, int]:
        """The work squares a card needs per stage, as its scenario card defines them."""
        rows = self._session.execute(
            sa.select(ScenarioCardWork.stage_id, ScenarioCardWork.squares).where(
                ScenarioCardWork.scenario_card_id == scenario_card_id
            )
        )
        return dict(rows.tuples().all())

    def squares_totals(self, scenario_id: uuid.UUID) -> dict[uuid.UUID, dict[uuid.UUID, int]]:
        """``squares_total`` of every card of a scenario at once (one query for a board)."""
        totals: dict[uuid.UUID, dict[uuid.UUID, int]] = {}
        for item in self.scenario_work(scenario_id):
            totals.setdefault(item.scenario_card_id, {})[item.stage_id] = item.squares
        return totals

    def set_squares_left(self, card_id: uuid.UUID, stage_id: uuid.UUID, value: int) -> None:
        work = self._session.get(CardWork, (card_id, stage_id))
        if work is not None:
            work.squares_left = value
            self._session.flush()

    def count_in_stage(self, team_id: uuid.UUID, stage_id: uuid.UUID) -> int:
        """Cards in a column that count against its WIP limit (the emergency card does not)."""
        return int(
            self._session.scalar(
                sa.select(sa.func.count())
                .select_from(Card)
                .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
                .where(
                    Card.team_id == team_id,
                    Card.stage_id == stage_id,
                    ScenarioCard.is_emergency.is_(False),
                )
            )
            or 0
        )

    def refresh(self, card: Card) -> None:
        """Reload a card after the database trigger moved it."""
        self._session.refresh(card)

    def entered_on_day(
        self, team_id: uuid.UUID, day: int, card_id: uuid.UUID | None = None
    ) -> set[uuid.UUID]:
        """Cards of the team that entered their current stage on ``day`` (0017, one step a day).

        The latest movement into the card's current column from another column counts: a move,
        a pull, an event or a card the facilitator put into Analysis. A movement without any
        actor is the start of the game (the start board and the five most valuable cards of
        day 1): those cards count as entered before the day began. A move inside a column (in
        progress to ready) is not an entry.
        """
        query = (
            sa.select(
                CardMovement.card_id,
                CardMovement.day,
                CardMovement.actor_participant_id,
                CardMovement.actor_facilitator_id,
            )
            .join(Card, Card.id == CardMovement.card_id)
            .where(
                CardMovement.team_id == team_id,
                CardMovement.to_stage_id == Card.stage_id,
                CardMovement.from_stage_id.is_distinct_from(CardMovement.to_stage_id),
            )
            .order_by(CardMovement.card_id, CardMovement.id.desc())
            .distinct(CardMovement.card_id)
        )
        if card_id is not None:
            query = query.where(CardMovement.card_id == card_id)
        return {
            row.card_id
            for row in self._session.execute(query)
            if row.day == day
            and (row.actor_participant_id is not None or row.actor_facilitator_id is not None)
        }

    def card_entered_on_day(self, team_id: uuid.UUID, card_id: uuid.UUID, day: int) -> bool:
        return card_id in self.entered_on_day(team_id, day, card_id)

    # ------------------------------------------------------------------ logs

    def find_movement(self, team_id: uuid.UUID, request_id: uuid.UUID) -> CardMovement | None:
        return self._session.scalars(
            sa.select(CardMovement).where(
                CardMovement.team_id == team_id, CardMovement.request_id == request_id
            )
        ).one_or_none()

    def add_movement(self, **fields: Any) -> CardMovement:
        movement = CardMovement(**fields)
        self._session.add(movement)
        self._session.flush()
        return movement

    def get_roll(self, team_id: uuid.UUID, stage_id: uuid.UUID, day: int) -> DiceRoll | None:
        return self._session.scalars(
            sa.select(DiceRoll).where(
                DiceRoll.team_id == team_id, DiceRoll.stage_id == stage_id, DiceRoll.day == day
            )
        ).one_or_none()

    def lock_cards(self, team_id: uuid.UUID) -> None:
        """Hold every card of the team until the commit, in a fixed order (closing a day)."""
        self._session.execute(
            sa.select(Card.id).where(Card.team_id == team_id).order_by(Card.id).with_for_update()
        )

    def lock_team(self, team_id: uuid.UUID) -> None:
        """Hold the team row until the commit, so a team's spends and moves run one by one.

        Spends from one die must not overdraw it, and two moves into one column must not both
        pass its WIP limit. Callers lock the card first, then the team.

        The roll itself cannot be locked: ``dice_rolls`` is an append-only log and the
        application role has no UPDATE right on it, which ``SELECT ... FOR UPDATE`` needs.
        """
        self._session.execute(
            sa.select(Team.id).where(Team.id == team_id).with_for_update(key_share=True)
        )

    def rolls_on_day(self, team_id: uuid.UUID, day: int) -> dict[uuid.UUID, int]:
        """The face of every die the team rolled on its ``day``, by stage."""
        rows = self._session.execute(
            sa.select(DiceRoll.stage_id, DiceRoll.value).where(
                DiceRoll.team_id == team_id, DiceRoll.day == day
            )
        )
        return {stage_id: value for stage_id, value in rows}  # noqa: C416 - Row, not tuple

    def points_spent_on_day(self, team_id: uuid.UUID, day: int) -> dict[uuid.UUID, int]:
        """The points the team spent on its ``day`` (work, help, unblocking), by the die's stage."""
        rows = self._session.execute(
            sa.select(PointSpend.source_stage_id, sa.func.sum(PointSpend.points_spent))
            .where(PointSpend.team_id == team_id, PointSpend.day == day)
            .group_by(PointSpend.source_stage_id)
        )
        return {stage_id: int(points) for stage_id, points in rows}

    def add_roll(self, **fields: Any) -> DiceRoll:
        roll = DiceRoll(**fields)
        self._session.add(roll)
        self._session.flush()
        return roll

    def points_spent(self, team_id: uuid.UUID, stage_id: uuid.UUID, day: int) -> int:
        return int(
            self._session.scalar(
                sa.select(sa.func.coalesce(sa.func.sum(PointSpend.points_spent), 0)).where(
                    PointSpend.team_id == team_id,
                    PointSpend.source_stage_id == stage_id,
                    PointSpend.day == day,
                )
            )
            or 0
        )

    def find_spend(self, team_id: uuid.UUID, request_id: uuid.UUID) -> PointSpend | None:
        return self._session.scalars(
            sa.select(PointSpend).where(
                PointSpend.team_id == team_id, PointSpend.request_id == request_id
            )
        ).one_or_none()

    def add_spend(self, **fields: Any) -> PointSpend:
        # The database clock, like the trigger that stamps cards.updated_at: unblocking progress
        # compares the two, so both must come from the same clock (and not from now(), which is
        # frozen for the whole transaction).
        spend = PointSpend(occurred_at=sa.func.clock_timestamp(), **fields)
        self._session.add(spend)
        self._session.flush()
        return spend

    # ------------------------------------------------------------------ session settings

    def stage_limits(self, session_id: uuid.UUID) -> dict[uuid.UUID, int]:
        rows = self._session.execute(
            sa.select(SessionStageLimit.stage_id, SessionStageLimit.wip_limit).where(
                SessionStageLimit.session_id == session_id
            )
        )
        return dict(rows.tuples().all())

    def team_results(self, session_id: uuid.UUID) -> list[dict[str, Any]]:
        rows = self._session.execute(
            sa.text(
                "SELECT team_id, team_name, done_cards, money_earned, "
                "avg_lead_time_days, avg_cycle_time_days, money_rank "
                "FROM team_results WHERE session_id = :session_id ORDER BY money_rank, team_name"
            ),
            {"session_id": session_id},
        )
        return [dict(row._mapping) for row in rows]

    # ------------------------------------------------------------------ step of the game (US-32)

    def waiting_event_titles(self, session_id: uuid.UUID) -> list[str]:
        """Events proposed by the AI that wait for the facilitator to apply or dismiss them
        (the events she planned herself wait for their day, not for her)."""
        return list(
            self._session.scalars(
                sa.select(GameEvent.title)
                .where(
                    GameEvent.session_id == session_id,
                    GameEvent.status.in_([EventStatus.PROPOSED, EventStatus.CONFIRMED]),
                    GameEvent.planned.is_(False),
                )
                .order_by(GameEvent.day, GameEvent.title)
            )
        )

    def event_applied_today(self, team_id: uuid.UUID, day: int, effect: EventEffect) -> bool:
        """A library event with this effect hit the team on its ``day``."""
        query = (
            sa.select(sa.func.count())
            .select_from(GameEventTeam)
            .join(GameEvent, GameEvent.id == GameEventTeam.event_id)
            .join(ScenarioEvent, ScenarioEvent.id == GameEvent.scenario_event_id)
            .where(
                GameEventTeam.team_id == team_id,
                GameEventTeam.day == day,
                GameEvent.status == EventStatus.APPLIED,
                ScenarioEvent.effect == effect,
            )
        )
        return bool(self._session.scalar(query))

    def day_rules(self, team_id: uuid.UUID, day: int) -> list[GameEvent]:
        """Applied events that hit the team on its ``day`` and change the dice (skip_roll,
        roll_modifier), in the order they were applied. Only the facilitator's own events carry
        these."""
        return list(
            self._session.scalars(
                sa.select(GameEvent)
                .join(GameEventTeam, GameEventTeam.event_id == GameEvent.id)
                .where(
                    GameEventTeam.team_id == team_id,
                    GameEventTeam.day == day,
                    GameEvent.status == EventStatus.APPLIED,
                    GameEvent.effect.in_([EventEffect.SKIP_ROLL, EventEffect.ROLL_MODIFIER]),
                )
                .order_by(GameEvent.applied_at, GameEvent.title)
            )
        )

    def team_count(self, session_id: uuid.UUID) -> int:
        query = sa.select(sa.func.count()).select_from(Team).where(Team.session_id == session_id)
        return int(self._session.scalar(query) or 0)

    def _open_emergency(self) -> sa.Select[Any]:
        """Emergency cards on the board that are not Done yet (US-13)."""
        return (
            sa.select(Card.team_id)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .join(ScenarioStage, ScenarioStage.id == Card.stage_id)
            .where(ScenarioCard.is_emergency.is_(True), ScenarioStage.kind == StageKind.WORK)
        )

    def emergency_cards(self, team_id: uuid.UUID) -> list[Card]:
        """The team's emergency cards that are on a work stage (not Done yet)."""
        query = (
            sa.select(Card)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .join(ScenarioStage, ScenarioStage.id == Card.stage_id)
            .where(
                Card.team_id == team_id,
                ScenarioCard.is_emergency.is_(True),
                ScenarioStage.kind == StageKind.WORK,
            )
        )
        return list(self._session.scalars(query))

    def has_scenario_card(self, team_id: uuid.UUID, scenario_card_id: uuid.UUID) -> bool:
        query = (
            sa.select(Card.id)
            .where(Card.team_id == team_id, Card.scenario_card_id == scenario_card_id)
            .limit(1)
        )
        return self._session.scalars(query).first() is not None

    def teams_with_open_emergency(self, session_id: uuid.UUID) -> set[uuid.UUID]:
        query = (
            self._open_emergency()
            .join(Team, Team.id == Card.team_id)
            .where(Team.session_id == session_id)
        )
        return set(self._session.scalars(query))

    def feedback_count(self, team_id: uuid.UUID) -> int:
        """The approved retrospective feedbacks of a team (US-23)."""
        query = sa.select(sa.func.count(AiDraft.id)).where(
            AiDraft.team_id == team_id,
            AiDraft.kind == AiDraftKind.RETRO_FEEDBACK,
            AiDraft.status == AiDraftStatus.APPROVED,
        )
        return int(self._session.scalar(query) or 0)

    # ------------------------------------------------------------------ refused actions (0021)

    def add_refusal(self, **fields: Any) -> None:
        self._session.add(RefusedActionLog(**fields))
        self._session.flush()

    def refusals_for_session(self, session_id: uuid.UUID) -> list[dict[str, Any]]:
        """Every refused action of the session, oldest first, with names instead of ids."""
        rows = self._session.execute(
            sa.select(
                Team.name.label("team_name"),
                RefusedActionLog.day,
                RefusedActionLog.occurred_at,
                Participant.display_name.label("participant_name"),
                RefusedActionLog.action,
                ScenarioCard.number.label("card_number"),
                RefusedActionLog.target,
                RefusedActionLog.code,
                RefusedActionLog.reason,
            )
            .join(Team, Team.id == RefusedActionLog.team_id)
            .outerjoin(Participant, Participant.id == RefusedActionLog.participant_id)
            .outerjoin(Card, Card.id == RefusedActionLog.card_id)
            .outerjoin(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .where(Team.session_id == session_id)
            .order_by(RefusedActionLog.id)
        )
        return [dict(row._mapping) for row in rows]

    # ------------------------------------------------------------------ live updates

    def session_version(self, session_id: uuid.UUID) -> str:
        """The session's own version and the sum of its teams' versions (0013 triggers).

        A sum, not the newest: two teams take numbers from one sequence, and the one that took
        the lower number may commit later; max() would not change then, and the dashboard would
        miss that commit until the safety poll. Every team's number only grows, so the sum
        changes on every commit. Clients only compare the string for equality.
        """
        row = self._session.execute(
            sa.text(
                "SELECT g.state_version, COALESCE(sum(t.state_version), 0) "
                "FROM game_sessions g LEFT JOIN teams t ON t.session_id = g.id "
                "WHERE g.id = :session_id GROUP BY g.state_version"
            ),
            {"session_id": session_id},
        ).one()
        return f"{row[0]}.{row[1]}"

    def team_version(self, team_id: uuid.UUID) -> str:
        row = self._session.execute(
            sa.text(
                "SELECT g.state_version, t.state_version FROM teams t "
                "JOIN game_sessions g ON g.id = t.session_id WHERE t.id = :team_id"
            ),
            {"team_id": team_id},
        ).one()
        return f"{row[0]}.{row[1]}"

    def count_help_opening(self, session_id: uuid.UUID) -> int:
        """Add 1 to the help counter in one statement (no lost update) and return it."""
        opened = self._session.scalar(
            sa.update(GameSession)
            .where(GameSession.id == session_id)
            .values(help_opened=GameSession.help_opened + 1)
            .returning(GameSession.help_opened)
        )
        return int(opened or 0)

    def points_by_team(self, session_id: uuid.UUID) -> dict[uuid.UUID, int]:
        """Dice points every team has spent so far (US-20: money per work point)."""
        rows = self._session.execute(
            sa.text(
                "SELECT t.id, COALESCE(sum(p.points_spent), 0) FROM teams t "
                "LEFT JOIN point_spends p ON p.team_id = t.id "
                "WHERE t.session_id = :session_id GROUP BY t.id"
            ),
            {"session_id": session_id},
        )
        return {team_id: int(points) for team_id, points in rows}

    def round_summary(self, team_id: uuid.UUID, first_day: int, last_day: int) -> dict[str, Any]:
        """For the team's days first_day..last_day (US-22): cards finished and money earned in
        those days, cards stuck in Development or Testing at the end of last_day, points spent."""
        row = self._session.execute(
            sa.text(
                "SELECT t.id AS team_id, t.name AS team_name, "
                "(SELECT count(*) FROM card_flow f WHERE f.team_id = t.id "
                " AND f.done_day BETWEEN :first_day AND :last_day) AS done_cards, "
                "(SELECT COALESCE(sum(f.value), 0) FROM card_flow f WHERE f.team_id = t.id "
                " AND f.done_day BETWEEN :first_day AND :last_day) AS money_earned, "
                "(SELECT count(*) FROM card_daily_state s WHERE s.team_id = t.id "
                " AND s.day = :last_day AND s.stage_code IN ('development', 'testing')) "
                " AS stuck_cards, "
                "(SELECT COALESCE(sum(p.points_spent), 0) FROM point_spends p "
                " WHERE p.team_id = t.id AND p.day BETWEEN :first_day AND :last_day) "
                " AS points_spent "
                "FROM teams t WHERE t.id = :team_id"
            ),
            {"team_id": team_id, "first_day": first_day, "last_day": last_day},
        ).one()
        return dict(row._mapping)

    def card_flow(self, team_id: uuid.UUID) -> list[dict[str, Any]]:
        rows = self._session.execute(
            sa.text(
                "SELECT card_number, title, value, pulled_day, done_day, lead_time_days, "
                "cycle_time_days "
                "FROM card_flow WHERE team_id = :team_id ORDER BY card_number"
            ),
            {"team_id": team_id},
        )
        return [dict(row._mapping) for row in rows]

    def movements_for_session(self, session_id: uuid.UUID) -> list[dict[str, Any]]:
        """Every logged movement of the session, oldest first, with names instead of ids."""
        rows = self._session.execute(
            sa.text(
                "SELECT m.id, m.team_id, t.name AS team_name, m.day, m.occurred_at, "
                "sc.number AS card_number, fs.code AS from_stage, fs.name AS from_stage_name, "
                "m.from_state, ts.code AS to_stage, ts.name AS to_stage_name, m.to_state, "
                "p.display_name AS participant_name, m.actor_facilitator_id, "
                "f.display_name AS facilitator_name, m.request_id, "
                "m.is_manual, m.comment "
                "FROM card_movements m "
                "JOIN teams t ON t.id = m.team_id "
                "JOIN cards c ON c.id = m.card_id "
                "JOIN scenario_cards sc ON sc.id = c.scenario_card_id "
                "LEFT JOIN scenario_stages fs ON fs.id = m.from_stage_id "
                "JOIN scenario_stages ts ON ts.id = m.to_stage_id "
                "LEFT JOIN participants p ON p.id = m.actor_participant_id "
                "LEFT JOIN facilitators f ON f.id = m.actor_facilitator_id "
                "WHERE t.session_id = :session_id ORDER BY m.id"
            ),
            {"session_id": session_id},
        )
        return [dict(row._mapping) for row in rows]

    # ------------------------------------------------------------------ events and blocks

    def backlog_cards(
        self, team_id: uuid.UUID, backlog_stage_id: uuid.UUID, *, lock: bool = False
    ) -> list[tuple[Card, ScenarioCard]]:
        """The team's cards still in the backlog, most valuable first (no emergency card);
        ``lock`` holds them until the commit (see ``_ranked``)."""
        return self._ranked(
            Card.team_id == team_id,
            Card.stage_id == backlog_stage_id,
            ScenarioCard.is_emergency.is_(False),
            lock=lock,
        )

    def top_cards_in_stage(
        self, team_id: uuid.UUID, stage_id: uuid.UUID, limit: int, *, lock: bool = False
    ) -> list[tuple[Card, ScenarioCard]]:
        """The most valuable cards of a column (in progress or ready, as in BA US-12) that are not
        blocked yet and not the emergency card: the cards a blocking event blocks; ``lock``
        holds the candidates until the commit (see ``_ranked``)."""
        return self._ranked(
            Card.team_id == team_id,
            Card.stage_id == stage_id,
            Card.is_blocked.is_(False),
            ScenarioCard.is_emergency.is_(False),
            lock=lock,
        )[:limit]

    def _ranked(
        self, *conditions: sa.ColumnElement[bool], lock: bool
    ) -> list[tuple[Card, ScenarioCard]]:
        """The cards that meet ``conditions``, most valuable first.

        Without ``lock`` this is a plain read (the AI preview of an event). With ``lock`` every
        candidate row is locked first, in card-id order, and only then ranked: an event that
        changes several cards of a team must hold all of them before its first UPDATE locks the
        team row (trigger ``cards_team_version``), because players lock a card first and the team
        second (``lock_team``); taking the cards one by one deadlocked with a player's spend or
        move. Locking all candidates in one fixed order, not just the top ones, keeps the order
        the same for every caller. Under READ COMMITTED, PostgreSQL re-checks the WHERE clause on
        the newest version of a row it had to wait for, so a card a player moved out of the
        column or that got blocked meanwhile drops out instead of being changed where it no
        longer is; ``populate_existing`` refreshes rows the session had loaded before.
        """
        query = (
            sa.select(Card, ScenarioCard)
            .join(ScenarioCard, ScenarioCard.id == Card.scenario_card_id)
            .where(*conditions)
        )
        if not lock:
            rows = self._session.execute(
                query.order_by(ScenarioCard.value.desc(), ScenarioCard.number)
            )
            return [(card, scenario_card) for card, scenario_card in rows]
        rows = self._session.execute(
            query.order_by(Card.id)
            .with_for_update(of=Card)
            .execution_options(populate_existing=True)
        )
        found = [(card, scenario_card) for card, scenario_card in rows]
        found.sort(key=lambda row: (-row[1].value, row[1].number))
        return found

    def emergency_scenario_card(self, scenario_id: uuid.UUID) -> ScenarioCard | None:
        return self._session.scalars(
            sa.select(ScenarioCard)
            .where(ScenarioCard.scenario_id == scenario_id, ScenarioCard.is_emergency.is_(True))
            .limit(1)
        ).one_or_none()

    def unblock_progress(self, card_id: uuid.UUID, stage_id: uuid.UUID, since: Any) -> int:
        """Points of the card's own stage spent on a blocked card since it was blocked."""
        return int(
            self._session.scalar(
                sa.select(sa.func.coalesce(sa.func.sum(PointSpend.points_spent), 0)).where(
                    PointSpend.card_id == card_id,
                    PointSpend.source_stage_id == stage_id,
                    PointSpend.target_stage_id == stage_id,
                    PointSpend.occurred_at >= since,
                )
            )
            or 0
        )
