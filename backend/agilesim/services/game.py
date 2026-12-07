"""Use cases of a running Startup Flow game: start, next day, dice, points, moves, results."""

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agilesim.core.constants import (
    BLOCK_RELEASE_POINTS,
    DAY_ONE_PULL,
    DICE_MAX,
    DICE_MIN,
    FIRST_ROUND_LAST_DAY,
    GAME_DAYS,
    HELP_DIVISOR,
    ROLE_FACILITATOR,
    ROLE_PARTICIPANT,
    STAGE_ANALYSIS,
    STAGE_BACKLOG,
    STAGE_DEVELOPMENT,
)
from agilesim.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
)
from agilesim.db.enums import (
    CardColumnState,
    EventEffect,
    EventStatus,
    SessionStatus,
    StageKind,
)
from agilesim.db.models import (
    Card,
    GameEvent,
    GameSession,
    Participant,
    PointSpend,
    ScenarioCard,
    ScenarioStage,
    Team,
)
from agilesim.repositories.events import EventRepository
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import (
    ParticipantRepository,
    SessionRepository,
    TeamRepository,
)
from agilesim.rules.events import effect_text, modified_points
from agilesim.rules.startup_flow import check_move, check_spend
from agilesim.schemas.game import (
    BoardOut,
    CardFlowOut,
    CardOut,
    CorrectionRequest,
    DashboardColumn,
    DashboardTeamOut,
    DiceOut,
    DiceRequest,
    MoveOut,
    MoveRequest,
    RoundOut,
    RoundTeamOut,
    SpendOut,
    SpendRequest,
    TeamResultOut,
    VersionOut,
    WipCounter,
)
from agilesim.services.board import Layout, build_layout, log_move
from agilesim.services.events import event_params, propose_events

RollDie = Callable[[], int]


def default_roll_die() -> int:
    """A fair die; ``secrets`` so that a player cannot predict the next value."""
    return secrets.randbelow(DICE_MAX - DICE_MIN + 1) + DICE_MIN


@dataclass(slots=True)
class PlayContext:
    team: Team
    game: GameSession
    participant: Participant
    layout: Layout


def roll_points(team: Team, stage_code: str, day: int, value: int, *, capped: bool = False) -> int:
    """Points a roll gives (US-14): after refactoring every later Development roll gives one
    point more (a 3 counts as 4, a 6 as 7, or 6 when the session caps the bonus at 6); on the
    refactoring day the whole roll went to it."""
    if stage_code != STAGE_DEVELOPMENT or team.refactored_on_day is None:
        return value
    if day == team.refactored_on_day:
        return 0
    if day < team.refactored_on_day:
        return value
    return min(value + 1, DICE_MAX) if capped else value + 1


def _rule_texts(rules: list[GameEvent]) -> list[str]:
    """What the applied events of the day do to the dice, as the players read it."""
    texts: list[str] = []
    for rule in rules:
        params = event_params(rule, None)
        if params is not None:
            texts.append(effect_text(params))
    return texts


def _no_roll_stages(rules: list[GameEvent]) -> list[str]:
    stages: set[str] = set()
    for rule in rules:
        stage = rule.effect_stage
        if rule.effect is EventEffect.SKIP_ROLL and stage is not None:
            stages.add(stage)
    return sorted(stages)


# Round 1: days 1-4 without WIP limits; Round 2: days 5-8 with them.
ROUNDS = ((1, FIRST_ROUND_LAST_DAY), (FIRST_ROUND_LAST_DAY + 1, GAME_DAYS))


def roi(money: Any, points: int) -> float | None:
    """Money per dice point (US-20), rounded to cents; None before any point is spent."""
    if not points:
        return None
    return round(float(money) / points, 2)


class GameService:
    def __init__(self, session: Session, roll_die: RollDie = default_roll_die) -> None:
        self._session = session
        self._roll_die = roll_die
        self._repo = GameRepository(session)
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._participants = ParticipantRepository(session)
        self._events = EventRepository(session)

    # ------------------------------------------------------------------ facilitator: day control

    def start(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """Deal the cards to every team, pull the first five (day 1) and open the game."""
        # Locked: a second start waits here and then sees that the game is running.
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError("The game has already started")
        teams = self._teams.list_for_session(game.id)
        if not teams:
            raise RuleViolationError("Add at least one team before starting")
        # US-03: everybody who joined plays in a team from day 1.
        without_team = self._participants.count_without_team(game.id)
        if without_team:
            noun = "participant has" if without_team == 1 else "participants have"
            raise RuleViolationError(f"{without_team} {noun} no team")
        layout = self._layout(game)
        playable = self._repo.playable_scenario_cards(game.scenario_id)
        in_backlog = [card for card in playable if card.start_stage_code is None]
        if len(in_backlog) < DAY_ONE_PULL:
            raise RuleViolationError(f"The scenario needs at least {DAY_ONE_PULL} backlog cards")
        work = self._repo.scenario_work(game.scenario_id)
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]

        for team in teams:
            self._repo.add_cards(team.id, playable, work, backlog.id)
            rows = self._repo.cards_with_scenario(team.id)
            # The start board (Q20): cards such as ID-101 (Testing) and ID-102 (Development)
            # begin the game in their column; their Lead Time counts from day 1.
            for card, scenario_card in rows:
                if scenario_card.start_stage_code is not None:
                    self._place_on_start_board(card, scenario_card, layout)
            waiting = [row for row in rows if row[1].start_stage_code is None]
            best_first = sorted(waiting, key=lambda row: (-row[1].value, row[1].number))
            for card, _ in best_first[:DAY_ONE_PULL]:
                self._log_move(card, 1, analysis, CardColumnState.IN_PROGRESS)

        game.status = SessionStatus.RUNNING
        game.current_day = 1
        game.started_at = datetime.now(UTC)
        propose_events(self._session, game, game.current_day)
        self._session.commit()
        return game

    def next_day(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        *,
        skip_events: bool = False,
        dismiss_event_ids: list[uuid.UUID] | None = None,
    ) -> GameSession:
        """Close the day; after the last day the game ends.

        An event still waiting for the facilitator stops the day from closing (US-11), unless
        she chooses to skip it: then it is dismissed. With ``dismiss_event_ids`` only the events
        she saw are dismissed; an event that appeared meanwhile stops the closing. The WIP
        limits are not switched on here; the facilitator does it after Retrospective 1 (US-15,
        ``set_wip_limits``).
        """
        # Locked: concurrent calls see each other's day instead of proposing the same events
        # twice (unique key violation) or overwriting the day.
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        waiting = [
            event
            for event, _ in self._events.list_for_session(game.id)
            if event.status in (EventStatus.PROPOSED, EventStatus.CONFIRMED)
        ]
        if dismiss_event_ids is not None:
            chosen = set(dismiss_event_ids)
            unseen = [event for event in waiting if event.id not in chosen]
        else:
            unseen = [] if skip_events else waiting
        if unseen:
            titles = ", ".join(f'"{event.title}"' for event in unseen)
            raise ConflictError(
                f"Apply or dismiss the event of the day before closing it: {titles}"
            )
        for event in waiting:
            event.status = EventStatus.DISMISSED
        if game.current_day >= GAME_DAYS:
            game.status = SessionStatus.FINISHED
            game.finished_at = datetime.now(UTC)
            game.timer_ends_at = None
            game.paused_at = None  # a finished game is not paused (m4)
        else:
            game.current_day += 1
            game.timer_ends_at = None  # the timer belonged to the closed day
            propose_events(self._session, game, game.current_day)
        self._session.commit()
        return game

    def set_paused(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, paused: bool
    ) -> GameSession:
        """Pause the game (players can look but not act) or resume it (US-06)."""
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        now = datetime.now(UTC)
        if paused and game.paused_at is None:
            game.paused_at = now
        elif not paused and game.paused_at is not None:
            # The day timer stood still during the pause (m4).
            if game.timer_ends_at is not None:
                game.timer_ends_at += now - game.paused_at
            game.paused_at = None
        self._session.commit()
        return game

    def correct_card(
        self,
        team_id: uuid.UUID,
        card_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        body: CorrectionRequest,
    ) -> CardOut:
        """Put a card into any column by hand, for example after a wrong drop (US-06).

        The rules are not checked: the facilitator corrects what went wrong. The log keeps a
        row marked manual with her and the comment, and the metrics follow the new position.
        """
        team, _ = self._team_and_game(team_id)
        # Locked: a correction that runs while the day is closed waits and gets the new day.
        game = self._owned_game(team.session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        comment = body.comment.strip()
        if not comment:
            raise RuleViolationError("Write why the card is moved")
        layout = self._layout(game)
        target = layout.by_code[body.to_stage]
        state = None
        if target.kind is StageKind.WORK:
            if body.to_state is None:
                raise RuleViolationError(f"Choose in progress or ready for {target.name}")
            state = CardColumnState(body.to_state)
        found = self._repo.get_card(team.id, card_id, lock=True)
        if found is None:
            raise NotFoundError("Card not found in this team")
        card, scenario_card = found
        if card.stage_id == target.id and card.stage_state == state:
            raise RuleViolationError("The card is already there")
        if card.is_blocked:
            # A corrected card starts clean: a block left on a card that moved out of its stage
            # could never be removed (m1).
            card.is_blocked = False
            card.unblock_points = None
            self._session.flush()
        self._log_move(
            card,
            game.current_day,
            target,
            state,
            actor_facilitator_id=facilitator_id,
            is_manual=True,
            comment=comment,
        )
        self._session.commit()
        return self._card_out(card, scenario_card, layout)

    def set_wip_limits(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, enabled: bool
    ) -> GameSession:
        """Switch the WIP limits on at the end of Round 1 (US-15); they stay on in Round 2.

        Cards already over a limit stay where they are; no card can enter that column until it
        holds fewer cards than the limit. The day of the switch is kept for the record.
        """
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.current_day < FIRST_ROUND_LAST_DAY:
            raise RuleViolationError(
                f"The WIP limits start with Round 2: switch them on from day {FIRST_ROUND_LAST_DAY}"
            )
        if not enabled and game.current_day > FIRST_ROUND_LAST_DAY:
            raise RuleViolationError("The WIP limits stay on in Round 2")
        if enabled and not game.wip_limits_enabled:
            game.wip_switched_on_day = game.current_day
        elif not enabled:
            game.wip_switched_on_day = None
        game.wip_limits_enabled = enabled
        self._session.commit()
        return game

    # ------------------------------------------------------------------ reading

    def board(self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> BoardOut:
        team, game = self._team_and_game(team_id)
        self._authorize_view(team, game, caller_id, role)
        layout = self._layout(game)
        cards = [
            self._card_out(card, scenario_card, layout)
            for card, scenario_card in self._repo.cards_with_scenario(team.id)
        ]
        wip = [
            WipCounter(
                stage=stage.code,
                count=self._repo.count_in_stage(team.id, stage.id),
                limit=layout.limits.get(stage.id),
            )
            for stage in layout.work_stages()
        ]
        rules = self._repo.day_rules(game.id, game.current_day)
        dice = self._dice_today(team, game, layout, rules)
        return BoardOut(
            team_id=team.id,
            day=game.current_day,
            wip_limits_enabled=game.wip_limits_enabled,
            cards=cards,
            wip=wip,
            dice=dice,
            timer_seconds_left=game.timer_seconds_left,
            paused=game.paused,
            refactoring_available=self._can_refactor(team, game),
            refactored_on_day=team.refactored_on_day,
            event_waiting=game.status is SessionStatus.RUNNING
            and self._repo.scenario_event_waiting(game.id, game.current_day),
            emergency_open=self._repo.open_emergency_card(team.id),
            rules_today=_rule_texts(rules),
            no_roll_stages=_no_roll_stages(rules),
        )

    def _can_refactor(self, team: Team, game: GameSession) -> bool:
        """The technical-debt event of today is applied and the team has not refactored."""
        return (
            game.status is SessionStatus.RUNNING
            and team.refactored_on_day is None
            and self._repo.event_applied_today(
                game.id, game.current_day, EventEffect.DEV_ROLL_BONUS
            )
        )

    def refactor(self, team_id: uuid.UUID, caller_id: uuid.UUID) -> DiceOut:
        """Spend the whole Development roll of today on refactoring (US-14, Q19).

        No card gets those points; every later Development roll of the team gives one point
        more. Allowed on the day of the applied technical-debt event, once the Development die
        is rolled and before any of its points is spent.
        """
        ctx = self._play_context(team_id, caller_id)
        day = ctx.game.current_day
        development = ctx.layout.by_code[STAGE_DEVELOPMENT]
        self._repo.lock_team(ctx.team.id)
        self._session.refresh(ctx.team)  # a spend or refactor that just committed (m3)
        if ctx.team.refactored_on_day is not None:
            raise ConflictError("Your team has already refactored")
        if not self._repo.event_applied_today(ctx.game.id, day, EventEffect.DEV_ROLL_BONUS):
            raise RuleViolationError(
                "Refactoring is possible on the day of the technical-debt event, once it is applied"
            )
        roll = self._repo.get_roll(ctx.team.id, development.id, day)
        if roll is None:
            raise RuleViolationError("Roll the Development die first")
        if self._repo.points_spent(ctx.team.id, development.id, day):
            raise RuleViolationError(
                "Refactoring takes the whole Development roll, and some points are already spent"
            )
        ctx.team.refactored_on_day = day
        self._session.commit()
        return DiceOut(stage=development.code, day=day, value=roll.value, points=0, points_left=0)

    def results(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[TeamResultOut]:
        """Money from Done cards, ranked (US-20). An emergency card still open after the last day
        is an unresolved emergency and costs the session's penalty (US-13, Q7; default 0)."""
        game = self._owned_game(session_id, facilitator_id)
        points = self._repo.points_by_team(game.id)
        open_emergency = self._repo.teams_with_open_emergency(game.id)
        finished = game.status is SessionStatus.FINISHED
        rows: list[dict[str, Any]] = []
        for row in self._repo.team_results(game.id):
            unresolved = finished and row["team_id"] in open_emergency
            penalty = Decimal(game.emergency_penalty) if unresolved else Decimal(0)
            rows.append(
                {
                    **row,
                    "money_earned": Decimal(row["money_earned"] or 0) - penalty,
                    "emergency_unresolved": unresolved,
                    "penalty": float(penalty),
                }
            )
        if any(row["penalty"] for row in rows):
            # Rank again by the money after the penalty (rank(): equal money, equal rank).
            ordered = sorted(rows, key=lambda row: -row["money_earned"])
            for row in rows:
                row["money_rank"] = 1 + sum(
                    1 for other in ordered if other["money_earned"] > row["money_earned"]
                )
            rows.sort(key=lambda row: (row["money_rank"], row["team_name"]))
        results = []
        for row in rows:
            spent = points.get(row["team_id"], 0)
            data: dict[str, Any] = {
                **row,
                "money_earned": float(row["money_earned"]),
                "points_spent": spent,
                "roi": roi(row["money_earned"], spent),
            }
            results.append(TeamResultOut.model_validate(data))
        return results

    def dashboard(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[DashboardTeamOut]:
        """All teams at a glance (US-21): cards per column with the WIP counters, blocked
        cards, Done, money and the average Lead Time."""
        game = self._owned_game(session_id, facilitator_id)
        layout = self._layout(game)
        results = {row["team_id"]: row for row in self._repo.team_results(game.id)}
        teams = []
        for team in self._teams.list_for_session(game.id):
            cards = [card for card, _ in self._repo.cards_with_scenario(team.id)]
            columns = [
                DashboardColumn(
                    stage=stage.code,
                    count=self._repo.count_in_stage(team.id, stage.id),
                    limit=layout.limits.get(stage.id) if game.wip_limits_enabled else None,
                )
                for stage in layout.work_stages()
            ]
            result = results.get(team.id, {})
            teams.append(
                DashboardTeamOut(
                    team_id=team.id,
                    team_name=team.name,
                    backlog_cards=sum(
                        1 for c in cards if layout.by_id[c.stage_id].code == STAGE_BACKLOG
                    ),
                    columns=columns,
                    blocked_cards=sum(1 for c in cards if c.is_blocked),
                    done_cards=int(result.get("done_cards") or 0),
                    money_earned=float(result.get("money_earned") or 0),
                    avg_lead_time_days=result.get("avg_lead_time_days"),
                )
            )
        return teams

    def session_version(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> VersionOut:
        """A value that changes whenever the facilitator's page would show something new."""
        game = self._owned_game(session_id, facilitator_id)
        return VersionOut(version=self._repo.session_version(game.id))

    def team_version(self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> VersionOut:
        """A value that changes whenever the team's board would show something new."""
        team, game = self._team_and_game(team_id)
        self._authorize_view(team, game, caller_id, role)
        return VersionOut(version=self._repo.team_version(team.id))

    def rounds(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[RoundOut]:
        """The metrics of every round that has started (US-22): Retrospective 1 after day 4,
        Round 1 and Round 2 side by side after day 8."""
        game = self._owned_game(session_id, facilitator_id)
        if game.status is SessionStatus.LOBBY:
            return []
        rounds = []
        for number, (first, last) in enumerate(ROUNDS, start=1):
            if game.current_day < first:
                break
            complete = game.status is SessionStatus.FINISHED or game.current_day > last
            # An unfinished round is shown up to today.
            until = last if complete else game.current_day
            teams = [
                RoundTeamOut(**row, roi=roi(row["money_earned"], row["points_spent"]))
                for row in self._repo.round_summary(game.id, first, until)
            ]
            rounds.append(
                RoundOut(
                    number=number, first_day=first, last_day=last, complete=complete, teams=teams
                )
            )
        return rounds

    def flow(self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> list[CardFlowOut]:
        team, game = self._team_and_game(team_id)
        self._authorize_view(team, game, caller_id, role)
        return [CardFlowOut(**row) for row in self._repo.card_flow(team.id)]

    # ------------------------------------------------------------------ players: dice

    def roll(self, team_id: uuid.UUID, caller_id: uuid.UUID, body: DiceRequest) -> DiceOut:
        ctx = self._play_context(team_id, caller_id)
        stage = ctx.layout.by_code[body.stage]
        day = ctx.game.current_day
        if self._repo.get_roll(ctx.team.id, stage.id, day) is not None:
            raise ConflictError(f"The {stage.name} die was already rolled today")
        rules = self._repo.day_rules(ctx.game.id, day)
        skipped = next(
            (
                rule
                for rule in rules
                if rule.effect is EventEffect.SKIP_ROLL and rule.effect_stage == stage.code
            ),
            None,
        )
        if skipped is not None:
            # An applied event of the facilitator's own: no roll of this stage today. A roll
            # made before the event was applied stays.
            raise RuleViolationError(f"No {stage.name} roll today: {skipped.title}")
        value = self._roll_die()
        try:
            self._repo.add_roll(
                team_id=ctx.team.id,
                stage_id=stage.id,
                day=day,
                value=value,
                rolled_by=ctx.participant.id,
                request_id=uuid.uuid4(),
            )
            self._session.commit()
        except IntegrityError as exc:  # two players rolled at the same moment
            self._session.rollback()
            raise ConflictError(f"The {stage.name} die was already rolled today") from exc
        points = self._points(ctx.team, ctx.game, stage.code, day, value, rules)
        return DiceOut(stage=stage.code, day=day, value=value, points=points, points_left=points)

    # ------------------------------------------------------------------ players: points

    def spend(self, team_id: uuid.UUID, caller_id: uuid.UUID, body: SpendRequest) -> SpendOut:
        ctx = self._play_context(team_id, caller_id)
        previous = self._repo.find_spend(ctx.team.id, body.request_id)
        if previous is not None:
            return self._replayed_spend(ctx, previous)

        found = self._repo.get_card(ctx.team.id, body.card_id, lock=True)
        if found is None:
            raise NotFoundError("Card not found in this team")
        card, scenario_card = found
        target = ctx.layout.by_id[card.stage_id]
        if target.kind is not StageKind.WORK:
            raise RuleViolationError("Points can only be spent on a card in a work stage")
        source = ctx.layout.by_code[body.source_stage]
        day = ctx.game.current_day
        self._repo.lock_team(ctx.team.id)
        self._session.refresh(ctx.team)  # a refactoring that just committed (m3)
        if not scenario_card.is_emergency and self._repo.open_emergency_card(ctx.team.id):
            # Day 7: the team throws every die at the critical bug until it is fixed (US-13).
            raise RuleViolationError("All dice go to the emergency card")
        roll = self._repo.get_roll(ctx.team.id, source.id, day)
        if roll is None:
            raise RuleViolationError(f"Roll the {source.name} die first")
        points = self._points(
            ctx.team, ctx.game, source.code, day, roll.value, self._repo.day_rules(ctx.game.id, day)
        )
        # A roll modifier applied after some points were spent never leaves less than nothing.
        points_left = max(0, points - self._repo.points_spent(ctx.team.id, source.id, day))
        if card.is_blocked:
            return self._spend_on_block(ctx, found, source, target, body, points_left)
        squares = self._repo.squares_left(card.id)
        left_here = squares.get(target.id, 0)

        crossed = check_spend(
            points=body.points,
            points_left=points_left,
            same_stage=source.id == target.id,
            help=body.help,
            squares_left=left_here,
            blocked=card.is_blocked,
            source_name=source.name,
            target_name=target.name,
        )
        try:
            self._repo.add_spend(
                team_id=ctx.team.id,
                card_id=card.id,
                day=day,
                source_stage_id=source.id,
                target_stage_id=target.id,
                points_spent=body.points,
                squares_crossed=crossed,
                actor_participant_id=ctx.participant.id,
                request_id=body.request_id,
            )
            self._repo.set_squares_left(card.id, target.id, left_here - crossed)
            if left_here - crossed == 0:
                # The player who crossed the last square made the card ready (US-17: every
                # movement names who made it).
                self._log_move(
                    card,
                    day,
                    target,
                    CardColumnState.READY,
                    actor_participant_id=ctx.participant.id,
                )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("This request could not be saved, please try again") from exc
        lost = 0 if source.id == target.id else body.points - crossed * HELP_DIVISOR
        return SpendOut(
            card=self._card_out(card, found[1], ctx.layout),
            points_spent=body.points,
            squares_crossed=crossed,
            points_lost_to_rounding=lost,
            points_left=points_left - body.points,
        )

    # ------------------------------------------------------------------ players: moves

    def move(
        self, team_id: uuid.UUID, card_id: uuid.UUID, caller_id: uuid.UUID, body: MoveRequest
    ) -> MoveOut:
        ctx = self._play_context(team_id, caller_id)
        previous = self._repo.find_movement(ctx.team.id, body.request_id)
        if previous is not None:
            found = self._repo.get_card(ctx.team.id, previous.card_id)
            if found is None:  # cannot happen: movements reference existing cards
                raise NotFoundError("Card not found in this team")
            return MoveOut(card=self._card_out(found[0], found[1], ctx.layout), replayed=True)

        found = self._repo.get_card(ctx.team.id, card_id, lock=True)
        if found is None:
            raise NotFoundError("Card not found in this team")
        card, scenario_card = found
        current = ctx.layout.by_id[card.stage_id]
        target = ctx.layout.by_code[body.to_stage]
        if card.is_blocked:
            raise RuleViolationError("Card blocked")
        # Two players moving different cards into the same column must not both pass the WIP
        # check: the team lock makes their counts and inserts run one after the other.
        self._repo.lock_team(ctx.team.id)
        squares = self._repo.squares_left(card.id)
        next_stage = ctx.layout.next_after(current)
        check_move(
            current=ctx.layout.info(current),
            target=ctx.layout.info(target),
            work_left_in_current=squares.get(current.id, 0),
            wip_enabled=ctx.game.wip_limits_enabled,
            cards_in_target=self._repo.count_in_stage(ctx.team.id, target.id),
            is_emergency=scenario_card.is_emergency,
            next_stage_name=next_stage.name if next_stage else None,
        )
        state = None
        if target.kind is StageKind.WORK:
            nothing_to_do = squares.get(target.id, 0) == 0
            state = CardColumnState.READY if nothing_to_do else CardColumnState.IN_PROGRESS
        try:
            self._log_move(
                card,
                ctx.game.current_day,
                target,
                state,
                actor_participant_id=ctx.participant.id,
                request_id=body.request_id,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("The card was moved by someone else, reload the board") from exc
        return MoveOut(card=self._card_out(card, scenario_card, ctx.layout), replayed=False)

    # ------------------------------------------------------------------ helpers

    def _owned_game(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, lock: bool = False
    ) -> GameSession:
        game = self._games.get_for_update(session_id) if lock else self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def _team_and_game(self, team_id: uuid.UUID) -> tuple[Team, GameSession]:
        team = self._teams.get(team_id)
        game = self._games.get(team.session_id) if team else None
        if team is None or game is None:
            raise NotFoundError("Team not found")
        return team, game

    def _authorize_view(
        self, team: Team, game: GameSession, caller_id: uuid.UUID, role: str
    ) -> None:
        if role == ROLE_FACILITATOR:
            if game.facilitator_id != caller_id:
                raise ForbiddenError("This session belongs to another facilitator")
            return
        participant = self._participants.get(caller_id) if role == ROLE_PARTICIPANT else None
        if participant is None or participant.team_id != team.id:
            raise ForbiddenError("You are not a player of this team")

    def _play_context(self, team_id: uuid.UUID, caller_id: uuid.UUID) -> PlayContext:
        team, game = self._team_and_game(team_id)
        participant = self._participants.get(caller_id)
        if participant is None or participant.team_id != team.id:
            raise ForbiddenError("You are not a player of this team")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.paused:  # US-06: the facilitator stopped the game for a moment
            raise ConflictError("Game paused")
        if self._repo.scenario_event_waiting(game.id, game.current_day):
            # UC-01 step 3, Q19: the event of the day is decided before the dice are used.
            raise ConflictError("Wait for the facilitator to decide the event of the day")
        return PlayContext(team=team, game=game, participant=participant, layout=self._layout(game))

    def _layout(self, game: GameSession) -> Layout:
        return build_layout(self._repo, game)

    def _log_move(
        self,
        card: Card,
        day: int,
        target: ScenarioStage,
        state: CardColumnState | None,
        **fields: Any,
    ) -> None:
        log_move(self._repo, card, day, target, state, **fields)

    def _place_on_start_board(
        self, card: Card, scenario_card: ScenarioCard, layout: Layout
    ) -> None:
        """Put a card into its start column on day 1, with no work left before that column."""
        start = layout.by_code[scenario_card.start_stage_code or STAGE_BACKLOG]
        squares = self._repo.squares_left(card.id)
        for stage in layout.work_stages():
            if stage.position < start.position and squares.get(stage.id):
                self._repo.set_squares_left(card.id, stage.id, 0)
        state = None
        if start.kind is StageKind.WORK:
            state = CardColumnState(scenario_card.start_state or CardColumnState.IN_PROGRESS)
            if not squares.get(start.id):
                state = CardColumnState.READY
        self._log_move(card, 1, start, state)

    def _card_out(self, card: Card, scenario_card: ScenarioCard, layout: Layout) -> CardOut:
        squares = self._repo.squares_left(card.id)
        return CardOut(
            id=card.id,
            number=scenario_card.number,
            title=scenario_card.title,
            value=float(scenario_card.value),
            is_emergency=scenario_card.is_emergency,
            stage=layout.by_id[card.stage_id].code,
            state=card.stage_state,
            is_blocked=card.is_blocked,
            squares_left={layout.by_id[stage_id].code: left for stage_id, left in squares.items()},
        )

    def _dice_today(
        self, team: Team, game: GameSession, layout: Layout, rules: list[GameEvent]
    ) -> list[DiceOut]:
        dice: list[DiceOut] = []
        for stage in layout.work_stages():
            roll = self._repo.get_roll(team.id, stage.id, game.current_day)
            if roll is None:
                continue
            spent = self._repo.points_spent(team.id, stage.id, game.current_day)
            points = self._points(team, game, stage.code, roll.day, roll.value, rules)
            dice.append(
                DiceOut(
                    stage=stage.code,
                    day=roll.day,
                    value=roll.value,
                    points=points,
                    points_left=max(0, points - spent),
                )
            )
        return dice

    @staticmethod
    def _points(
        team: Team,
        game: GameSession,
        stage_code: str,
        day: int,
        value: int,
        rules: list[GameEvent],
    ) -> int:
        """Points of a roll: the refactoring bonus (US-14), then the roll modifiers of the day's
        applied events, never below 0. On the refactoring day the whole roll went to it."""
        points = roll_points(team, stage_code, day, value, capped=game.dev_bonus_capped)
        if stage_code == STAGE_DEVELOPMENT and team.refactored_on_day == day:
            return points
        modifier = sum(
            rule.effect_points or 0
            for rule in rules
            if rule.effect is EventEffect.ROLL_MODIFIER and rule.effect_stage == stage_code
        )
        return modified_points(points, modifier)

    def _spend_on_block(
        self,
        ctx: PlayContext,
        found: tuple[Card, ScenarioCard],
        source: ScenarioStage,
        target: ScenarioStage,
        body: SpendRequest,
        points_left: int,
    ) -> SpendOut:
        """Points on a BLOCKED card only remove the block: full points of the card's own stage
        (3 Development points for the scenario's day-3 event, or what the facilitator's event
        set in ``unblock_points``)."""
        card, scenario_card = found
        if source.id != target.id:
            raise RuleViolationError(f"Card blocked: only {target.name} points can unblock it")
        if body.points > points_left:
            noun = "point" if points_left == 1 else "points"
            raise RuleViolationError(f"Only {points_left} {noun} left")
        done = self._repo.unblock_progress(card.id, target.id, card.updated_at)
        needed = (card.unblock_points or BLOCK_RELEASE_POINTS) - done
        if body.points > needed:
            noun = "point is" if needed == 1 else "points are"
            raise RuleViolationError(f"Only {needed} more {noun} needed to unblock the card")
        try:
            # The log row says "points spent in <stage>"; no square is crossed out, the points
            # went to the block, which is why the response reports zero squares.
            self._repo.add_spend(
                team_id=ctx.team.id,
                card_id=card.id,
                day=ctx.game.current_day,
                source_stage_id=source.id,
                target_stage_id=target.id,
                points_spent=body.points,
                squares_crossed=body.points,
                actor_participant_id=ctx.participant.id,
                request_id=body.request_id,
            )
            if body.points == needed:
                card.is_blocked = False
                card.unblock_points = None
                self._session.flush()
                self._repo.refresh(card)
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("This request could not be saved, please try again") from exc
        return SpendOut(
            card=self._card_out(card, scenario_card, ctx.layout),
            points_spent=body.points,
            squares_crossed=0,
            points_lost_to_rounding=0,
            points_left=points_left - body.points,
        )

    def _replayed_spend(self, ctx: PlayContext, spend: PointSpend) -> SpendOut:
        found = self._repo.get_card(ctx.team.id, spend.card_id)
        if found is None:
            raise NotFoundError("Card not found in this team")
        roll = self._repo.get_roll(ctx.team.id, spend.source_stage_id, spend.day)
        source = ctx.layout.by_id[spend.source_stage_id]
        left = (
            max(
                0,
                self._points(
                    ctx.team,
                    ctx.game,
                    source.code,
                    spend.day,
                    roll.value,
                    self._repo.day_rules(ctx.game.id, spend.day),
                )
                - self._repo.points_spent(ctx.team.id, spend.source_stage_id, spend.day),
            )
            if roll
            else 0
        )
        same = spend.source_stage_id == spend.target_stage_id
        return SpendOut(
            card=self._card_out(found[0], found[1], ctx.layout),
            points_spent=spend.points_spent,
            squares_crossed=spend.squares_crossed,
            points_lost_to_rounding=0
            if same
            else spend.points_spent - spend.squares_crossed * HELP_DIVISOR,
            points_left=left,
            replayed=True,
        )
