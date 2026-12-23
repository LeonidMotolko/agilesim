"""Use cases of a running Startup Flow game: start, team days, dice, points, moves, results.

Every team plays at its own pace (0017): a team has its own day, and its captain closes it once
every die of the day is rolled and at least one point is spent. The facilitator can close a
team's day too, past those conditions with ``force``.

A card makes one step a day. It takes points in its stage from the moment it is there; when its
last square is crossed out it stays "in progress" until the day closes, the night puts it into
the stage's Done list (``_finish_day``), and from the next day the team can pull it into the next
stage and work on it there at once.
"""

import logging
import secrets
import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from agilesim.core.constants import (
    BLOCK_RELEASE_POINTS,
    DAY_ONE_PULL,
    DICE_MAX,
    DICE_MIN,
    HELP_DIVISOR,
    ROLE_FACILITATOR,
    ROLE_PARTICIPANT,
    STAGE_ANALYSIS,
    STAGE_BACKLOG,
    STAGE_DEVELOPMENT,
)
from agilesim.core.errors import (
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
)
from agilesim.db.enums import (
    CardColumnState,
    EventEffect,
    RefusedAction,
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
    CloseDayOut,
    CorrectionRequest,
    DashboardColumn,
    DashboardTeamOut,
    DiceOut,
    DiceRequest,
    MoveOut,
    MoveRequest,
    NextDayRequest,
    RoundOut,
    RoundTeamOut,
    SpendOut,
    SpendRequest,
    TeamResultOut,
    VersionOut,
    WipCounter,
)
from agilesim.services.board import Layout, TeamToday, build_layout, log_move
from agilesim.services.events import EventService, event_params
from agilesim.services.retro import RETRO_RUNNING, RetroService, roi
from agilesim.services.teams import captaincy, refresh_captain

logger = logging.getLogger(__name__)

RollDie = Callable[[], int]
REASON_MAX = 500  # refused_actions.reason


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


def _finished_today(card: Card, squares: dict[uuid.UUID, int]) -> bool:
    """The card has no work left in its stage and waits there for the end of the day.

    ``squares``: stage id -> work squares left on the card."""
    return card.stage_state is CardColumnState.IN_PROGRESS and not squares.get(card.stage_id)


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


def team_rounds(team: Team, total_days: int) -> list[tuple[int, int, int]]:
    """The rounds of a team as (number, first day, last day): Round 2 starts on the team's day
    when the WIP limits were first switched on (0017); without limits the game is one round."""
    start = team.wip_from_day
    if start is None or start > total_days:
        return [(1, 1, total_days)]
    if start <= 1:
        return [(2, 1, total_days)]  # limits from the first day: no round without them
    return [(1, 1, start - 1), (2, start, total_days)]


def stage_list(names: list[str]) -> str:
    """'Analysis', 'Analysis and Testing', 'Analysis, Development and Testing'."""
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


class GameService:
    def __init__(self, session: Session, roll_die: RollDie = default_roll_die) -> None:
        self._session = session
        self._roll_die = roll_die
        self._repo = GameRepository(session)
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._participants = ParticipantRepository(session)
        self._events = EventRepository(session)
        self._retros = RetroService(session)
        self._planned = EventService(session)

    # ------------------------------------------------------------------ facilitator: game control

    def start(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """Deal the cards to every team, pull the first five (day 1) and open the game; a game
        timer set in the lobby starts now."""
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
            raise RuleViolationError(
                f"The game needs at least {DAY_ONE_PULL} backlog cards to start; "
                f"now there are {len(in_backlog)}. Add some under Cards."
            )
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
                state = CardColumnState.IN_PROGRESS
                if not self._repo.squares_left(card.id).get(analysis.id):
                    state = CardColumnState.READY  # a card without Analysis work
                # No actor: the start of the game, before day 1 begins (one step a day).
                self._log_move(card, 1, analysis, state)
            team.current_day = 1
            team.finished_at = None
            team.wip_from_day = None
            refresh_captain(team, self._participants.members(team.id))

        game.status = SessionStatus.RUNNING
        game.current_day = 1
        now = datetime.now(UTC)
        game.started_at = now
        if game.timer_minutes:
            # The game timer set in the lobby counts from the start (0018).
            game.timer_ends_at = now + timedelta(minutes=game.timer_minutes)
        self._session.flush()
        for team in teams:
            self._planned.run_due(game, team)  # the events planned for day 1 in the lobby
        self._session.commit()
        return game

    def close_day(
        self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str, body: NextDayRequest
    ) -> BoardOut:
        with self._refusals_logged(team_id, caller_id, RefusedAction.CLOSE_DAY):
            return self._close_day(team_id, caller_id, role, body)

    def _close_day(
        self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str, body: NextDayRequest
    ) -> BoardOut:
        """Close the team's day (the captain, or the facilitator); after its last day the team
        has finished, and when every team has finished the game ends.

        The day closes once every die of the day is rolled (a die an event forbids today
        excepted) and at least one point is spent (unless no card can take any); the facilitator
        may force it past those two. Closing the day set for the retrospective starts it (0020).
        ``expected_day`` is the day the caller saw: another day means that someone closed it
        meanwhile, and a second click must not close the next day too.
        """
        team, game = self._team_and_game(team_id)
        facilitator = role == ROLE_FACILITATOR
        if facilitator:
            if game.facilitator_id != caller_id:
                raise ForbiddenError("This session belongs to another facilitator")
        else:
            participant = self._participants.get(caller_id) if role == ROLE_PARTICIPANT else None
            if participant is None or participant.team_id != team.id:
                raise ForbiddenError("You are not a player of this team")
            if body.force:
                raise ForbiddenError("Only the facilitator can close a day past its conditions")
            captain = captaincy(team, self._participants.members(team.id)).captain
            if captain is None or captain.id != participant.id:
                raise ForbiddenError("Only the captain of the team closes its day")
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        # The session first, then the team's cards, then the team: closes of all teams run one by
        # one (the session's highest day and the end of the game are worked out from every team),
        # and a spend, move or roll of this team that is still running finishes before its day
        # is checked. The players lock a card before the team too, so nobody waits in a circle.
        game = self._owned_game(game.id, game.facilitator_id, lock=True)
        self._repo.lock_cards(team.id)
        locked = self._teams.get_for_update(team.id)
        if locked is None:  # cannot happen: teams are deleted only with their session
            raise NotFoundError("Team not found")
        team = locked
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.paused:
            raise ConflictError("Game paused")
        if team.finished_at is not None:
            raise ConflictError(f"{team.name} has finished the game")
        if body.expected_day != team.current_day:
            raise ConflictError(
                f"{team.name} is on day {team.current_day}, not day {body.expected_day}: "
                "reload the board"
            )
        if self._retros.running(team.id):
            # Not a condition to force: the retrospective is ended first.
            raise ConflictError(f"{team.name} is in its retrospective: end it first")
        layout = self._layout(game)
        status = self.close_status(team, game, layout)
        if not status.allowed and not (facilitator and body.force):
            reasons = " ".join(status.reasons)
            raise RuleViolationError(f"Day {team.current_day} cannot close yet. {reasons}")
        now = datetime.now(UTC)
        actor: dict[str, Any] = {
            "actor_facilitator_id" if facilitator else "actor_participant_id": caller_id
        }
        last_day = team.current_day >= game.total_days
        self._finish_day(team, layout, last_day=last_day, actor=actor)
        if last_day:
            team.finished_at = now
        else:
            closed = team.current_day
            team.current_day += 1
            self._retros.start_after_day(team, game, closed)
            self._session.flush()
            # The events planned for the new day hit the team as its day begins (0022).
            self._planned.run_due(game, team)
        self._session.flush()
        teams = self._teams.list_for_session(game.id)
        game.current_day = max(other.current_day for other in teams)
        if all(other.finished_at is not None for other in teams):
            self._finish(game, teams, now)
        self._session.commit()
        return self.board(team.id, caller_id, role)

    def _finish_day(
        self, team: Team, layout: Layout, *, last_day: bool, actor: dict[str, Any]
    ) -> None:
        """The night after a day: every card finished in its stage goes to the stage's Done list,
        and the team can pull it on from the next day.

        After the last day there is no next day, so the cards finished in the last work stage
        are released: they reach Done and earn their money. A blocked card stays where it is.
        The log rows name who closed the day (US-17)."""
        squares = self._repo.squares_left_by_card(team.id)
        for card, _ in self._repo.cards_with_scenario(team.id):
            stage = layout.by_id[card.stage_id]
            if stage.kind is not StageKind.WORK or card.is_blocked:
                continue
            if _finished_today(card, squares.get(card.id, {})):
                self._log_move(card, team.current_day, stage, CardColumnState.READY, **actor)
            following = layout.next_after(stage)
            if (
                last_day
                and card.stage_state is CardColumnState.READY
                and following is not None
                and following.kind is StageKind.DONE
            ):
                self._log_move(card, team.current_day, following, None, **actor)

    def finish(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """End the game for every team now (the facilitator's decision, for example when the
        time of the class is over)."""
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        self._finish(game, self._teams.list_for_session(game.id), datetime.now(UTC))
        self._session.commit()
        return game

    def _finish(self, game: GameSession, teams: list[Team], now: datetime) -> None:
        self._retros.end_all(teams, now)
        for team in teams:
            if team.finished_at is None:
                team.finished_at = now
        game.status = SessionStatus.FINISHED
        game.finished_at = now
        game.timer_ends_at = None  # the game timer stops; its length stays for the record
        game.paused_at = None  # a finished game is not paused (m4)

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
            # The game timer stood still during the pause (m4).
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
        row marked manual with her and the comment, on the team's day, and the metrics follow
        the new position.
        """
        team, _ = self._team_and_game(team_id)
        # Locked: a correction that runs while the team's day is closed waits and gets the
        # new day.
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
        self._session.refresh(team)
        self._log_move(
            card,
            max(team.current_day, 1),
            target,
            state,
            actor_facilitator_id=facilitator_id,
            is_manual=True,
            comment=comment,
        )
        self._session.commit()
        entered = self._repo.card_entered_on_day(team.id, card.id, team.current_day)
        return self._card_out(card, scenario_card, layout, entered_today=entered)

    def set_wip_limits(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, enabled: bool
    ) -> GameSession:
        """Switch the WIP limits on or off, on any day (0017).

        Cards already over a limit stay where they are; no card can enter that column until it
        holds fewer cards than the limit. The first switch-on starts Round 2 of every team on
        its own day (``teams.wip_from_day``); switching off again on that same day of a team is
        a change of mind and forgets it.
        """
        game = self._owned_game(session_id, facilitator_id, lock=True)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        teams = self._teams.list_for_session(game.id)
        for team in teams:
            if enabled and team.wip_from_day is None and team.finished_at is None:
                team.wip_from_day = max(team.current_day, 1)
            elif not enabled and team.wip_from_day == team.current_day:
                team.wip_from_day = None
        if enabled and game.wip_switched_on_day is None:
            game.wip_switched_on_day = max(game.current_day, 1)
        elif not enabled and all(team.wip_from_day is None for team in teams):
            game.wip_switched_on_day = None
        game.wip_limits_enabled = enabled
        self._session.commit()
        return game

    # ------------------------------------------------------------------ reading

    def board(self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> BoardOut:
        team, game = self._team_and_game(team_id)
        self._authorize_view(team, game, caller_id, role)
        # Before the data: a change that commits meanwhile makes the version too old, never too
        # new, and the page then simply loads the board again.
        version = f"{game.state_version}.{team.state_version}"
        layout = self._layout(game)
        today = TeamToday(self._repo, team)
        totals = self._repo.squares_totals(game.scenario_id)
        cards = [
            self._card_out(
                card,
                scenario_card,
                layout,
                entered_today=card.id in today.entered,
                totals=totals,
                squares=today.squares.get(card.id, {}),
            )
            for card, scenario_card in today.cards
        ]
        wip = [
            WipCounter(
                stage=stage.code,
                count=sum(
                    1
                    for card, scenario_card in today.cards
                    if card.stage_id == stage.id and not scenario_card.is_emergency
                ),
                limit=layout.limits.get(stage.id),
            )
            for stage in layout.work_stages()
        ]
        retro = self._retros.current(team)
        members = self._participants.members(team.id)
        captain = captaincy(team, members).captain
        # The calling player's own captain vote: the vote form hides once it is set.
        me: Participant | None = None
        if role == ROLE_PARTICIPANT:
            me = next((member for member in members if member.id == caller_id), None)
        return BoardOut(
            team_id=team.id,
            version=version,
            day=team.current_day,
            total_days=game.total_days,
            finished=team.finished_at is not None,
            captain_id=captain.id if captain else None,
            captain_name=captain.display_name if captain else None,
            is_captain=role == ROLE_PARTICIPANT and captain is not None and captain.id == caller_id,
            my_vote_id=me.captain_vote_id if me is not None else None,
            close_day=self.close_status(
                team, game, layout, today=today, in_retro=retro is not None
            ),
            retro=retro,
            feedback_count=self._repo.feedback_count(team.id),
            wip_limits_enabled=game.wip_limits_enabled,
            cards=cards,
            wip=wip,
            dice=self._dice_today(team, game, layout, today),
            timer_seconds_left=game.timer_seconds_left,
            paused=game.paused,
            refactoring_available=self._can_refactor(team, game),
            refactored_on_day=team.refactored_on_day,
            emergency_open=any(
                scenario_card.is_emergency and layout.by_id[card.stage_id].kind is StageKind.WORK
                for card, scenario_card in today.cards
            ),
            rules_today=_rule_texts(today.rules),
            no_roll_stages=_no_roll_stages(today.rules),
        )

    def close_status(
        self,
        team: Team,
        game: GameSession,
        layout: Layout,
        *,
        today: TeamToday | None = None,
        in_retro: bool | None = None,
    ) -> CloseDayOut:
        """Whether the team's day can close now, and what is missing, as the players read it:
        every die of the day rolled (a stage whose roll an event forbids today is exempt) and
        at least one point spent (work, help, unblocking or refactoring). Points that are left
        never stop the day, and on a day when no card can take a point none is asked for."""
        if game.status is not SessionStatus.RUNNING:
            return CloseDayOut(allowed=False, reasons=["The game is not running."])
        if team.finished_at is not None:
            return CloseDayOut(allowed=False, reasons=["Your team has finished the game."])
        if game.paused:
            return CloseDayOut(allowed=False, reasons=["The game is paused."])
        if self._retros.running(team.id) if in_retro is None else in_retro:
            return CloseDayOut(allowed=False, reasons=["Your team is in its retrospective."])
        today = today or TeamToday(self._repo, team)
        not_rolled = [stage for stage in layout.work_stages() if stage.id not in today.rolls]
        skipped = _no_roll_stages(today.rules) if not_rolled else []
        missing = [stage.name for stage in not_rolled if stage.code not in skipped]
        reasons: list[str] = []
        if missing:
            noun = "die" if len(missing) == 1 else "dice"
            reasons.append(f"Roll the {stage_list(missing)} {noun}.")
        spent = bool(today.spent) or team.refactored_on_day == team.current_day
        # With dice still to roll the points of today are not known yet.
        if not spent and (missing or self._can_spend(team, game, layout, today)):
            reasons.append("Spend at least one point.")
        return CloseDayOut(allowed=not reasons, reasons=reasons)

    def _can_spend(self, team: Team, game: GameSession, layout: Layout, today: TeamToday) -> bool:
        """Whether any card can take a point of today's dice.

        It cannot when every card in a work stage has no work left there, or when the dice that
        could help give less than 2 points: such a day would otherwise never
        close without the facilitator."""
        points = {die.stage: die.points_left for die in self._dice_today(team, game, layout, today)}
        help_possible = max(points.values(), default=0) >= HELP_DIVISOR
        candidates: list[tuple[Card, ScenarioCard, ScenarioStage]] = []
        for card, scenario_card in today.cards:
            stage = layout.by_id[card.stage_id]
            if stage.kind is not StageKind.WORK:
                continue
            if card.is_blocked or today.squares.get(card.id, {}).get(stage.id):
                candidates.append((card, scenario_card, stage))
        # The critical bug takes every die while it can take points (US-13).
        emergencies = [item for item in candidates if item[1].is_emergency]
        return any(
            points.get(stage.code, 0) >= 1 or (help_possible and not card.is_blocked)
            for card, _, stage in emergencies or candidates
        )

    def _can_refactor(self, team: Team, game: GameSession) -> bool:
        """The technical-debt event hit the team today and the team has not refactored."""
        return (
            game.status is SessionStatus.RUNNING
            and team.finished_at is None
            and team.refactored_on_day is None
            and self._repo.event_applied_today(
                team.id, team.current_day, EventEffect.DEV_ROLL_BONUS
            )
        )

    def refactor(self, team_id: uuid.UUID, caller_id: uuid.UUID) -> DiceOut:
        with self._refusals_logged(team_id, caller_id, RefusedAction.REFACTOR):
            return self._refactor(team_id, caller_id)

    def _refactor(self, team_id: uuid.UUID, caller_id: uuid.UUID) -> DiceOut:
        """Spend the whole Development roll of today on refactoring (US-14, Q19).

        No card gets those points; every later Development roll of the team gives one point
        more. Allowed on the team's day the technical-debt event hit it, once the Development
        die is rolled and before any of its points is spent.
        """
        ctx = self._play_context(team_id, caller_id)
        development = ctx.layout.by_code[STAGE_DEVELOPMENT]
        day = self._lock_team_day(ctx.team)
        if ctx.team.refactored_on_day is not None:
            raise ConflictError("Your team has already refactored")
        if not self._repo.event_applied_today(ctx.team.id, day, EventEffect.DEV_ROLL_BONUS):
            raise RuleViolationError(
                "Refactoring is possible on the day the technical-debt event hits your team"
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
        """Money from Done cards, ranked (US-20). An emergency card still open after a team's
        last day is an unresolved emergency and costs the session's penalty (US-13, Q7; default
        0)."""
        game = self._owned_game(session_id, facilitator_id)
        points = self._repo.points_by_team(game.id)
        open_emergency = self._repo.teams_with_open_emergency(game.id)
        finished_teams = {
            team.id
            for team in self._teams.list_for_session(game.id)
            if team.finished_at is not None or game.status is SessionStatus.FINISHED
        }
        rows: list[dict[str, Any]] = []
        for row in self._repo.team_results(game.id):
            unresolved = row["team_id"] in finished_teams and row["team_id"] in open_emergency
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
        """All teams at a glance (US-21): each team's day, cards per column with the WIP
        counters, blocked cards, Done, money and the average Lead Time."""
        game = self._owned_game(session_id, facilitator_id)
        layout = self._layout(game)
        results = {row["team_id"]: row for row in self._repo.team_results(game.id)}
        cards_by_team = self._repo.cards_by_team(game.id)
        teams = []
        for team in self._teams.list_for_session(game.id):
            cards = cards_by_team.get(team.id, [])
            columns = [
                DashboardColumn(
                    stage=stage.code,
                    count=sum(1 for c in cards if c.stage_id == stage.id and not c.is_emergency),
                    limit=layout.limits.get(stage.id) if game.wip_limits_enabled else None,
                )
                for stage in layout.work_stages()
            ]
            result = results.get(team.id, {})
            teams.append(
                DashboardTeamOut(
                    team_id=team.id,
                    team_name=team.name,
                    current_day=team.current_day,
                    finished=team.finished_at is not None,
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
        """The metrics of every round a team has started (US-22), per team: Round 2 of a team
        starts on its day when the WIP limits were first switched on (0017), so Retrospective 1
        compares Round 1 with Round 2 of each team on its own days."""
        game = self._owned_game(session_id, facilitator_id)
        if game.status is SessionStatus.LOBBY:
            return []
        by_round: dict[int, list[RoundTeamOut]] = {}
        for team in self._teams.list_for_session(game.id):
            for number, first, last in team_rounds(team, game.total_days):
                if team.current_day < first:
                    continue
                complete = (
                    team.finished_at is not None
                    or game.status is SessionStatus.FINISHED
                    or team.current_day > last
                )
                # An unfinished round is shown up to the team's day.
                until = last if complete else team.current_day
                row = self._repo.round_summary(team.id, first, until)
                by_round.setdefault(number, []).append(
                    RoundTeamOut(
                        team_id=row["team_id"],
                        team_name=row["team_name"],
                        done_cards=int(row["done_cards"]),
                        money_earned=float(row["money_earned"]),
                        stuck_cards=int(row["stuck_cards"]),
                        points_spent=int(row["points_spent"]),
                        roi=roi(row["money_earned"], int(row["points_spent"])),
                        first_day=first,
                        last_day=last,
                        complete=complete,
                    )
                )
        rounds = []
        for number in sorted(by_round):
            teams = sorted(by_round[number], key=lambda item: item.team_name)
            rounds.append(
                RoundOut(
                    number=number,
                    first_day=min(item.first_day for item in teams),
                    last_day=max(item.last_day for item in teams),
                    complete=all(item.complete for item in teams),
                    teams=teams,
                )
            )
        return rounds

    def flow(self, team_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> list[CardFlowOut]:
        team, game = self._team_and_game(team_id)
        self._authorize_view(team, game, caller_id, role)
        return [
            CardFlowOut(**row, elapsed_days=row["lead_time_days"])
            for row in self._repo.card_flow(team.id)
        ]

    # ------------------------------------------------------------------ players: dice

    def roll(self, team_id: uuid.UUID, caller_id: uuid.UUID, body: DiceRequest) -> DiceOut:
        with self._refusals_logged(team_id, caller_id, RefusedAction.ROLL, target=body.stage):
            return self._roll(team_id, caller_id, body)

    def _roll(self, team_id: uuid.UUID, caller_id: uuid.UUID, body: DiceRequest) -> DiceOut:
        ctx = self._play_context(team_id, caller_id)
        stage = ctx.layout.by_code[body.stage]
        day = self._lock_team_day(ctx.team)
        if self._repo.get_roll(ctx.team.id, stage.id, day) is not None:
            raise ConflictError(f"The {stage.name} die was already rolled today")
        rules = self._repo.day_rules(ctx.team.id, day)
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
        with self._refusals_logged(
            team_id,
            caller_id,
            RefusedAction.SPEND,
            card_id=body.card_id,
            target=body.source_stage,
        ):
            return self._spend(team_id, caller_id, body)

    def _spend(self, team_id: uuid.UUID, caller_id: uuid.UUID, body: SpendRequest) -> SpendOut:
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
        # A refactoring or a closed day that just committed is seen from here on (m3).
        day = self._lock_team_day(ctx.team)
        if not scenario_card.is_emergency and self._emergency_takes_points(ctx):
            # The critical bug: the team throws every die at it until it is fixed (US-13).
            raise RuleViolationError("All dice go to the emergency card")
        roll = self._repo.get_roll(ctx.team.id, source.id, day)
        if roll is None:
            raise RuleViolationError(f"Roll the {source.name} die first")
        points = self._points(
            ctx.team, ctx.game, source.code, day, roll.value, self._repo.day_rules(ctx.team.id, day)
        )
        # A roll modifier applied after some points were spent never leaves less than nothing.
        points_left = max(0, points - self._repo.points_spent(ctx.team.id, source.id, day))
        if card.is_blocked:
            return self._spend_on_block(ctx, found, source, target, body, points_left, day)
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
            # A finished card stays in progress today: closing the day makes it ready.
            self._repo.set_squares_left(card.id, target.id, left_here - crossed)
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

    def _emergency_takes_points(self, ctx: PlayContext) -> bool:
        """The emergency card can take points now, so every die goes to it (US-13).

        While it cannot (its stage has no work left and it waits for the next day to move on),
        the team works on its other cards: otherwise no die could be used at all on such a
        day."""
        return any(
            self._repo.squares_left(card.id).get(card.stage_id)
            for card in self._repo.emergency_cards(ctx.team.id)
        )

    # ------------------------------------------------------------------ players: moves

    def move(
        self, team_id: uuid.UUID, card_id: uuid.UUID, caller_id: uuid.UUID, body: MoveRequest
    ) -> MoveOut:
        with self._refusals_logged(
            team_id, caller_id, RefusedAction.MOVE, card_id=card_id, target=body.to_stage
        ):
            return self._move(team_id, card_id, caller_id, body)

    def _move(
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
        day = self._lock_team_day(ctx.team)
        squares = self._repo.squares_left(card.id)
        next_stage = ctx.layout.next_after(current)
        if _finished_today(card, squares):
            raise RuleViolationError(
                f"ID-{scenario_card.number} was finished in {current.name} today: it can move on "
                f"from day {day + 1}"
            )
        if card.stage_state is CardColumnState.READY and self._repo.card_entered_on_day(
            ctx.team.id, card.id, day
        ):
            # A card without work in this stage: one step a day all the same.
            raise RuleViolationError(
                f"ID-{scenario_card.number} entered {current.name} today: it can move on from "
                f"day {day + 1}"
            )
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
                day,
                target,
                state,
                actor_participant_id=ctx.participant.id,
                request_id=body.request_id,
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("The card was moved by someone else, reload the board") from exc
        entered = target.kind is not StageKind.DONE
        return MoveOut(
            card=self._card_out(card, scenario_card, ctx.layout, entered_today=entered),
            replayed=False,
        )

    # ------------------------------------------------------------------ refused actions (0021)

    @contextmanager
    def _refusals_logged(
        self,
        team_id: uuid.UUID,
        caller_id: uuid.UUID,
        action: RefusedAction,
        *,
        card_id: uuid.UUID | None = None,
        target: str | None = None,
    ) -> Generator[None]:
        """Log an action of a player that the rules refuse, then let the refusal go on.

        UC-02 step 4a: the board and the movement log stay as they were, and the refusal is
        written with its reason to a log of its own (K4 in the pilot). A player of another team
        (403) is not logged: it says nothing about this team's play."""
        try:
            yield
        except (RuleViolationError, ConflictError) as refusal:
            # Nothing of the refused action may be saved with the log row, and its locks go.
            self._session.rollback()
            try:
                self._log_refusal(team_id, caller_id, action, card_id, target, refusal)
            except SQLAlchemyError:
                # The player still gets the reason; only the log row is lost.
                self._session.rollback()
                logger.warning("a refused action could not be logged", exc_info=True)
            raise

    def _log_refusal(
        self,
        team_id: uuid.UUID,
        caller_id: uuid.UUID,
        action: RefusedAction,
        card_id: uuid.UUID | None,
        target: str | None,
        refusal: DomainError,
    ) -> None:
        team = self._teams.get(team_id)
        player = self._participants.get(caller_id)
        if team is None or player is None or player.team_id != team.id:
            return
        known = card_id is not None and self._repo.get_card(team.id, card_id) is not None
        self._repo.add_refusal(
            team_id=team.id,
            participant_id=player.id,
            card_id=card_id if known else None,
            day=team.current_day,
            action=action,
            target=target,
            code=refusal.code,
            reason=refusal.message[:REASON_MAX],
        )
        self._session.commit()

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
        if team.finished_at is not None:
            raise ConflictError("Your team has finished the game")
        return PlayContext(team=team, game=game, participant=participant, layout=self._layout(game))

    def _lock_team_day(self, team: Team) -> int:
        """Lock the team row until the commit and return the team's day as it is now.

        A day the captain closed meanwhile is seen here, so no roll, spend or move lands on a
        day that is already closed; the team must not have finished meanwhile either."""
        self._repo.lock_team(team.id)
        self._session.refresh(team)
        if team.finished_at is not None:
            raise ConflictError("Your team has finished the game")
        if self._retros.running(team.id):
            raise ConflictError(RETRO_RUNNING)
        return team.current_day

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

    def _unblock_points_left(self, card: Card) -> int:
        """Points of the card's own stage that still remove its block."""
        done = self._repo.unblock_progress(card.id, card.stage_id, card.updated_at)
        return (card.unblock_points or BLOCK_RELEASE_POINTS) - done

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

    def _card_out(
        self,
        card: Card,
        scenario_card: ScenarioCard,
        layout: Layout,
        *,
        entered_today: bool | None = None,
        totals: dict[uuid.UUID, dict[uuid.UUID, int]] | None = None,
        squares: dict[uuid.UUID, int] | None = None,
    ) -> CardOut:
        """``totals`` and ``squares`` (left on this card): read once for a whole board."""
        if squares is None:
            squares = self._repo.squares_left(card.id)
        total = (totals or {}).get(scenario_card.id)
        if total is None:
            total = self._repo.squares_total(scenario_card.id)
        if entered_today is None:
            team = self._teams.get(card.team_id)
            day = team.current_day if team is not None else 0
            entered_today = self._repo.card_entered_on_day(card.team_id, card.id, day)
        return CardOut(
            id=card.id,
            number=scenario_card.number,
            title=scenario_card.title,
            value=float(scenario_card.value),
            is_emergency=scenario_card.is_emergency,
            stage=layout.by_id[card.stage_id].code,
            state=card.stage_state,
            is_blocked=card.is_blocked,
            unblock_points_left=self._unblock_points_left(card) if card.is_blocked else None,
            squares_left={layout.by_id[stage_id].code: left for stage_id, left in squares.items()},
            squares_total={layout.by_id[stage_id].code: work for stage_id, work in total.items()},
            entered_today=entered_today,
            finished_today=_finished_today(card, squares),
        )

    def _dice_today(
        self, team: Team, game: GameSession, layout: Layout, today: TeamToday
    ) -> list[DiceOut]:
        dice: list[DiceOut] = []
        for stage in layout.work_stages():
            value = today.rolls.get(stage.id)
            if value is None:
                continue
            points = self._points(team, game, stage.code, team.current_day, value, today.rules)
            dice.append(
                DiceOut(
                    stage=stage.code,
                    day=team.current_day,
                    value=value,
                    points=points,
                    points_left=max(0, points - today.spent.get(stage.id, 0)),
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
        day: int,
    ) -> SpendOut:
        """Points on a BLOCKED card only remove the block: full points of the card's own stage
        (3 Development points for the scenario's Integration error, or what the facilitator's
        event set in ``unblock_points``)."""
        card, scenario_card = found
        if source.id != target.id:
            raise RuleViolationError(f"Card blocked: only {target.name} points can unblock it")
        if body.points > points_left:
            noun = "point" if points_left == 1 else "points"
            raise RuleViolationError(f"Only {points_left} {noun} left")
        needed = self._unblock_points_left(card)
        if body.points > needed:
            noun = "point is" if needed == 1 else "points are"
            raise RuleViolationError(f"Only {needed} more {noun} needed to unblock the card")
        try:
            # The log row says "points spent in <stage>"; no square is crossed out, the points
            # went to the block, which is why the response reports zero squares.
            self._repo.add_spend(
                team_id=ctx.team.id,
                card_id=card.id,
                day=day,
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
                    self._repo.day_rules(ctx.team.id, spend.day),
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
