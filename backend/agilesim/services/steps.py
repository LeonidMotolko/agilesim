"""The current step of the game for the facilitator, and the help for it (US-32).

The step bar tells the facilitator what to do next, so she can run the game without a second
facilitator checking her steps. Since 0017 every team plays at its own pace: the step lists the
day of each team and whether its captain can close it. An event proposed by the AI that waits
comes first, but it never stops the teams. Every opening of the help is counted for the pilot.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from agilesim.core.errors import ForbiddenError, NotFoundError
from agilesim.db.enums import SessionStatus
from agilesim.db.models import GameSession
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.services.board import build_layout
from agilesim.services.game import GameService
from agilesim.services.retro import RetroService

PLAY_RULE = "Each team rolls all three dice, spends points, then its captain closes the day."

HELP: dict[str, str] = {
    "lobby": (
        "Create the teams, edit the cards of the session if you like, then share the join code: "
        "every player joins a team on the join page and votes for a captain. Start the game when "
        "the teams are complete; day 1 begins with the five most valuable cards in Analysis on "
        "every board."
    ),
    "decide_event": (
        "An event waits for your decision: apply it to its teams or dismiss it. The teams go on "
        "playing meanwhile; an applied event hits each team on the day it is on."
    ),
    "paused": (
        "The game is paused: the teams can look at their boards, but they cannot roll, spend, "
        "move or close a day, and the game timer stands still. Resume the game to go on."
    ),
    "retro": (
        "A team is in its retrospective: it looks at its numbers and does not play, the other "
        "teams go on. Discuss the cards that reached Done, the cards stuck in Development and "
        "Testing and the money earned, then agree on a change such as WIP limits (you switch them "
        "on yourself, they never go on alone). The timer only shows the time: the team plays on "
        "when you end the retrospective under Retrospective."
    ),
    "play": (
        "Every team plays at its own pace. A team rolls each of its three dice once a day "
        "(Analysis, Development, Testing), spends the points on its cards (help from another "
        "stage counts half). A card finished today stays in progress until the day closes; the "
        "next day it is in the Done list, and the team moves it to the next column and works on "
        "it there. When every die is rolled and at least one point is spent, the team's captain "
        "closes the day. Trigger events from the library, or plan them for a day, and "
        "switch the WIP limits on or off whenever you want; you can close a team's day yourself."
    ),
    "close": (
        "Every team still playing can close its day: their captains close it when the cards "
        "are moved. A team that has closed its last day has finished; the game ends when every "
        "team has finished, or when you finish it."
    ),
    "finished": (
        "The game is over. Lead the debrief with the rounds side by side (Round 1 against "
        "Round 2 of each team), the results ranked by money and the flow metrics, and download "
        "the log for your records."
    ),
}


@dataclass(frozen=True)
class TeamProgress:
    """A team as the step sees it: its day, and whether its captain can close it now."""

    name: str
    day: int
    finished: bool
    can_close: bool
    in_retro: bool = False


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


def _team_line(team: TeamProgress) -> str:
    if team.finished:
        return f"{team.name}: finished"
    if team.in_retro:
        return f"{team.name}: day {team.day}, in its retrospective"
    if team.can_close:
        return f"{team.name}: day {team.day}, ready to close"
    return f"{team.name}: day {team.day}"


def current_step(game: GameSession, teams: list[TeamProgress], waiting: list[str]) -> Step:
    """The step for the facilitator, from the session, its teams and the events that wait."""
    day = game.current_day
    if game.status is SessionStatus.LOBBY:
        count = len(teams)
        detail = f"{count} team{'s' if count != 1 else ''} so far; {game.total_days} days"
        return Step("lobby", 0, "Add teams and start the game", detail, close_allowed=False)
    if game.status is SessionStatus.FINISHED:
        detail = "The results and the rounds are under Results, the log under Settings."
        return Step("finished", day, "The game is over: lead the debrief", detail, False)
    if game.paused:
        detail = "Moves, rolls, spends and closing days wait until you resume the game."
        return Step("paused", day, "Game paused", detail, False)
    summary = "; ".join(_team_line(team) for team in teams) + "."
    if waiting:
        names = ", ".join(waiting)
        detail = f"Waiting: {names}. The teams play on meanwhile. {summary}"
        return Step("decide_event", day, "Decide the waiting event", detail, True)
    in_retro = [team.name for team in teams if team.in_retro]
    if in_retro:
        title = f"Retrospective: {', '.join(in_retro)}"
        return Step("retro", day, title, f"{summary} The other teams play on.", True)
    playing = [team for team in teams if not team.finished]
    if playing and all(team.can_close for team in playing):
        title = "Captains can close their days"
        return Step("close", day, title, f"{summary} {PLAY_RULE}", True)
    return Step("play", day, "Teams play at their own pace", f"{summary} {PLAY_RULE}", True)


class StepService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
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
        teams = self._teams.list_for_session(game.id)
        progress: list[TeamProgress] = []
        if game.status is SessionStatus.RUNNING and not game.paused:
            layout = build_layout(self._repo, game)
            days = GameService(self._session)
            retros = RetroService(self._session)
            in_retro = retros.running_teams(game.id)
            for team in teams:
                status = days.close_status(team, game, layout, in_retro=team.id in in_retro)
                progress.append(
                    TeamProgress(
                        team.name,
                        team.current_day,
                        team.finished_at is not None,
                        status.allowed,
                        in_retro=team.id in in_retro,
                    )
                )
        else:
            progress = [
                TeamProgress(team.name, team.current_day, team.finished_at is not None, False)
                for team in teams
            ]
        step = current_step(game, progress, self._repo.waiting_event_titles(game.id))
        return step, game.help_opened

    def open_help(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> int:
        """Count one opening of the help; returns the new total."""
        game = self._owned_game(session_id, facilitator_id)
        opened = self._repo.count_help_opening(game.id)
        self._session.commit()
        return opened
