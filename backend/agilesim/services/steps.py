"""The current step of the game for the facilitator, and the help for it (US-32).

The step bar tells the facilitator what to do next, so she can run the game without a second
facilitator checking her steps. A waiting event comes first and blocks closing the day; then the
teams play; then the day can be closed. Every opening of the help is counted for the pilot.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from agilesim.core.constants import FIRST_ROUND_LAST_DAY, GAME_DAYS, ROLLS_PER_DAY
from agilesim.core.errors import ForbiddenError, NotFoundError
from agilesim.db.enums import EventEffect, SessionStatus
from agilesim.db.models import GameSession
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import SessionRepository

HELP: dict[str, str] = {
    "lobby": (
        "Create the teams, then share the join code: every player joins a team on the join "
        "page. Start the game when the teams are complete; day 1 begins with the five most "
        "valuable cards in Analysis on every board."
    ),
    "decide_event": (
        "Read the event of the day to the teams. Confirm it to change the boards as the card "
        "says, or dismiss it. The teams roll the dice only after the event is decided, and the "
        "day can be closed only then, because an event can be applied only on its own day."
    ),
    "paused": (
        "The game is paused: the teams can look at their boards, but they cannot roll, spend "
        "or move, and the day timer stands still. Resume the game to go on."
    ),
    "switch_on_wip": (
        "Round 2 is played with WIP limits: Analysis 2, Development 3, Testing 2. Switch them "
        "on before the teams move cards. Cards already over a limit stay; no card can enter "
        "that column until it holds fewer cards than the limit."
    ),
    "play": (
        "Every team rolls three dice once a day (Analysis, Development, Testing), spends the "
        "points on its cards (help from another stage counts half) and moves finished cards "
        "one column forward. Cards only move forward. When the teams are done, close the day."
    ),
    "close": (
        "All teams have rolled their three dice today. Close the day when they have moved their "
        "cards: the next day starts and its event, if any, appears in Events."
    ),
    "finished": (
        "The game is over. Lead the debrief with the rounds side by side (Retrospective 1 "
        "against Round 2), the results ranked by money and the flow metrics, and download "
        "the log for your records."
    ),
}


@dataclass(frozen=True)
class Step:
    code: str
    day: int
    title: str
    detail: str
    close_allowed: bool

    @property
    def help(self) -> str:
        return HELP[self.code]


def current_step(
    game: GameSession,
    waiting: list[str],
    teams_total: int,
    teams_rolled: int,
    *,
    dice: int = ROLLS_PER_DAY,
) -> Step:
    """The step for the facilitator, from the session, its waiting events and today's rolls.

    ``dice`` is the number of dice a team can roll today: fewer than three when an applied event
    of the facilitator's own skips the roll of a stage."""
    day = game.current_day
    if game.status is SessionStatus.LOBBY:
        teams = f"{teams_total} team{'s' if teams_total != 1 else ''} so far"
        return Step("lobby", 0, "Add teams and start the game", teams, close_allowed=False)
    if game.status is SessionStatus.FINISHED:
        detail = "The rounds, the results and the log are below."
        return Step("finished", day, "The game is over: lead the debrief", detail, False)
    close = "Finish the game" if day >= GAME_DAYS else f"Close day {day}"
    if game.paused:
        detail = "Moves, rolls and spends wait until you resume the game."
        return Step("paused", day, "Game paused", detail, False)
    if waiting:
        names = ", ".join(waiting)
        detail = f"Waiting: {names}. The teams roll after it is decided; then {close}."
        return Step("decide_event", day, f"Day {day}: confirm the event", detail, False)
    if day > FIRST_ROUND_LAST_DAY and not game.wip_limits_enabled:
        detail = "Round 2 is played with the limits Analysis 2, Development 3, Testing 2."
        return Step("switch_on_wip", day, f"Day {day}: switch on the WIP limits", detail, False)
    which = "all three dice" if dice >= ROLLS_PER_DAY else f"the {dice} dice allowed"
    rolled = f"{teams_rolled} of {teams_total} teams have rolled {which} today."
    if day == FIRST_ROUND_LAST_DAY:
        rolled += " After this day: Retrospective 1 and the WIP limits of Round 2."
    if teams_total > 0 and teams_rolled >= teams_total:
        return Step("close", day, close, rolled, True)
    title = f"Day {day}: pull cards, then roll the dice"
    return Step("play", day, title, rolled, True)


class StepService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._games = SessionRepository(session)
        self._repo = GameRepository(session)

    def _owned_game(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def step(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[Step, int]:
        """The current step and how often the help was opened in this session."""
        game = self._owned_game(session_id, facilitator_id)
        skipped = {
            rule.effect_stage
            for rule in self._repo.day_rules(game.id, game.current_day)
            if rule.effect is EventEffect.SKIP_ROLL
        }
        dice = max(ROLLS_PER_DAY - len(skipped), 1)
        step = current_step(
            game,
            self._repo.waiting_event_titles(game.id),
            self._repo.team_count(game.id),
            self._repo.teams_rolled(game.id, game.current_day, dice),
            dice=dice,
        )
        return step, game.help_opened

    def open_help(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> int:
        """Count one opening of the help; returns the new total."""
        game = self._owned_game(session_id, facilitator_id)
        opened = self._repo.count_help_opening(game.id)
        self._session.commit()
        return opened
