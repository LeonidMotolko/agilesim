"""Use cases of a running Startup Flow game: start, next day, dice, points, moves, results."""

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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
from agilesim.rules.startup_flow import check_move, check_spend
from agilesim.schemas.game import (
    BoardOut,
    CardFlowOut,
    CardOut,
    CorrectionRequest,
    DiceOut,
    DiceRequest,
    MoveOut,
    MoveRequest,
    RoundOut,
    RoundTeamOut,
    SpendOut,
    SpendRequest,
    TeamResultOut,
    WipCounter,
)
from agilesim.services.board import Layout, build_layout, log_move
from agilesim.services.events import propose_events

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


def roll_points(team: Team, stage_code: str, day: int, value: int) -> int:
    """Points a roll gives (US-14): after refactoring every later Development roll gives one
    point more (a 3 counts as 4, a 6 as 7); on the refactoring day the whole roll went to it."""
    if stage_code != STAGE_DEVELOPMENT or team.refactored_on_day is None:
        return value
    if day == team.refactored_on_day:
        return 0
    return value + 1 if day > team.refactored_on_day else value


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
        if len(playable) < DAY_ONE_PULL:
            raise RuleViolationError(f"The scenario needs at least {DAY_ONE_PULL} backlog cards")
        work = self._repo.scenario_work(game.scenario_id)
        backlog = layout.by_code[STAGE_BACKLOG]
        analysis = layout.by_code[STAGE_ANALYSIS]

        for team in teams:
            self._repo.add_cards(team.id, playable, work, backlog.id)
            rows = self._repo.cards_with_scenario(team.id)
            best_first = sorted(rows, key=lambda row: (-row[1].value, row[1].number))
            for card, _ in best_first[:DAY_ONE_PULL]:
                self._log_move(card, 1, analysis, CardColumnState.IN_PROGRESS)

        game.status = SessionStatus.RUNNING
        game.current_day = 1
        game.started_at = datetime.now(UTC)
        propose_events(self._session, game, game.current_day)
        self._session.commit()
        return game

    def next_day(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, skip_events: bool = False
    ) -> GameSession:
        """Close the day; after the last day the game ends.

        An event still waiting for the facilitator stops the day from closing (US-11), unless
        she chooses to skip it: then it is dismissed. The WIP limits are not switched on here;
        the facilitator does it after Retrospective 1 (US-15, ``set_wip_limits``).
        """
        # Locked: concurrent calls see each other's day instead of proposing the same events
        # twice (unique key violation) or overwriting the day.
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        waiting = [
            event
            for event, _ in self._events.list_for_session(game.id)
            if event.status in (EventStatus.PROPOSED, EventStatus.CONFIRMED)
        ]
        if waiting and not skip_events:
            titles = ", ".join(f'"{event.title}"' for event in waiting)
            raise ConflictError(
                f"Apply or dismiss the event of the day before closing it: {titles}"
            )
        for event in waiting:
            event.status = EventStatus.DISMISSED
        if game.current_day >= GAME_DAYS:
            game.status = SessionStatus.FINISHED
            game.finished_at = datetime.now(UTC)
            game.timer_ends_at = None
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
        if paused and game.paused_at is None:
            game.paused_at = datetime.now(UTC)
        elif not paused:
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
        team, game = self._team_and_game(team_id)
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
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
        """Switch the WIP limits on (or off again) from the end of Round 1 (US-15).

        Cards already over a limit stay where they are; no card can enter that column until it
        holds fewer cards than the limit.
        """
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.current_day < FIRST_ROUND_LAST_DAY:
            raise RuleViolationError(
                f"The WIP limits start with Round 2: switch them on from day {FIRST_ROUND_LAST_DAY}"
            )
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
        dice = self._dice_today(team, game, layout)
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
        game = self._owned_game(session_id, facilitator_id)
        points = self._repo.points_by_team(game.id)
        results = []
        for row in self._repo.team_results(game.id):
            spent = points.get(row["team_id"], 0)
            results.append(
                TeamResultOut(**row, points_spent=spent, roi=roi(row["money_earned"], spent))
            )
        return results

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
        points = roll_points(ctx.team, stage.code, day, value)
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
        card, _ = found
        target = ctx.layout.by_id[card.stage_id]
        if target.kind is not StageKind.WORK:
            raise RuleViolationError("Points can only be spent on a card in a work stage")
        source = ctx.layout.by_code[body.source_stage]
        day = ctx.game.current_day
        self._repo.lock_team(ctx.team.id)
        roll = self._repo.get_roll(ctx.team.id, source.id, day)
        if roll is None:
            raise RuleViolationError(f"Roll the {source.name} die first")
        points_left = roll_points(ctx.team, source.code, day, roll.value) - self._repo.points_spent(
            ctx.team.id, source.id, day
        )
        if card.is_blocked:
            return self._spend_on_block(ctx, found, source, target, body, points_left)
        squares = self._repo.squares_left(card.id)
        left_here = squares.get(target.id, 0)

        crossed = check_spend(
            points=body.points,
            points_left=points_left,
            same_stage=source.id == target.id,
            squares_left=left_here,
            blocked=card.is_blocked,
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
        if game.paused:  # US-06: the facilitator stopped the game for a moment
            raise ConflictError("Game paused")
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

    def _dice_today(self, team: Team, game: GameSession, layout: Layout) -> list[DiceOut]:
        dice: list[DiceOut] = []
        for stage in layout.work_stages():
            roll = self._repo.get_roll(team.id, stage.id, game.current_day)
            if roll is None:
                continue
            spent = self._repo.points_spent(team.id, stage.id, game.current_day)
            points = roll_points(team, stage.code, roll.day, roll.value)
            dice.append(
                DiceOut(
                    stage=stage.code,
                    day=roll.day,
                    value=roll.value,
                    points=points,
                    points_left=points - spent,
                )
            )
        return dice

    def _spend_on_block(
        self,
        ctx: PlayContext,
        found: tuple[Card, ScenarioCard],
        source: ScenarioStage,
        target: ScenarioStage,
        body: SpendRequest,
        points_left: int,
    ) -> SpendOut:
        """Points on a BLOCKED card only remove the block (3 full Development points)."""
        card, scenario_card = found
        if source.code != STAGE_DEVELOPMENT or target.code != STAGE_DEVELOPMENT:
            raise RuleViolationError("Card blocked: only Development points can unblock it")
        if body.points > points_left:
            noun = "point" if points_left == 1 else "points"
            raise RuleViolationError(f"Only {points_left} {noun} left")
        done = self._repo.unblock_progress(card.id, target.id, card.updated_at)
        needed = BLOCK_RELEASE_POINTS - done
        if body.points > needed:
            noun = "point is" if needed == 1 else "points are"
            raise RuleViolationError(f"Only {needed} more {noun} needed to unblock the card")
        try:
            # The log row says "points spent in Development"; no square is crossed out, the
            # points went to the block, which is why the response reports zero squares.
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
            roll_points(ctx.team, source.code, spend.day, roll.value)
            - self._repo.points_spent(ctx.team.id, spend.source_stage_id, spend.day)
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
