"""LegoScrum, simplified phase 2 (US-26, US-29, US-30, US-31; UC-03).

The facilitator is the Product Owner: she fills the shared product backlog (story points 1 to
12), gives every team a capacity, moves items into each team's sprint during planning, runs the
phases with a timer (planning, sprinting, review, retrospective) and accepts or rejects every
item at the review. The velocity of a sprint is the story points of the accepted items. The
building itself happens on the team whiteboards (Q9): the platform keeps the plan, the timer, the
review and the numbers.
"""

import uuid
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.core.constants import ROLE_FACILITATOR
from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError, RuleViolationError
from agilesim.db.enums import SessionStatus, SprintItemStatus, SprintPhase
from agilesim.db.models import BacklogItem, GameSession, Participant, SprintItem, Team
from agilesim.repositories.sessions import (
    ParticipantRepository,
    SessionRepository,
    TeamRepository,
)
from agilesim.schemas.scrum import (
    BacklogItemCreate,
    BacklogItemOut,
    BacklogItemUpdate,
    ScrumStateOut,
    ScrumTeamOut,
    SprintItemOut,
    VelocityOut,
)

PHASES = (
    SprintPhase.PLANNING,
    SprintPhase.SPRINTING,
    SprintPhase.REVIEW,
    SprintPhase.RETROSPECTIVE,
)
# Minutes of each phase in the supervisor's scenario; the last of three sprints is longer.
PHASE_MINUTES = {
    SprintPhase.PLANNING: 3,
    SprintPhase.SPRINTING: 8,
    SprintPhase.REVIEW: 5,
    SprintPhase.RETROSPECTIVE: 4,
}
LAST_SPRINT_MINUTES = {
    SprintPhase.PLANNING: 3,
    SprintPhase.SPRINTING: 10,
    SprintPhase.REVIEW: 7,
    SprintPhase.RETROSPECTIVE: 5,
}
DEFAULT_SPRINTS = 3


def phase_minutes(phase: SprintPhase, sprint: int, sprint_count: int) -> int:
    """Length of a phase: the third (last) sprint of the scenario has more time (US-31)."""
    last = sprint == sprint_count and sprint_count >= DEFAULT_SPRINTS
    return (LAST_SPRINT_MINUTES if last else PHASE_MINUTES)[phase]


def velocity(items: list[tuple[int, SprintItemStatus]]) -> int:
    """Story points of the accepted items of a sprint (US-30)."""
    return sum(points for points, status in items if status is SprintItemStatus.ACCEPTED)


class ScrumService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._participants = ParticipantRepository(session)

    # ------------------------------------------------------------------ access

    def _scrum_game(self, session_id: uuid.UUID, *, lock: bool = False) -> GameSession:
        game = self._games.get_for_update(session_id) if lock else self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.sprint_count is None:
            raise ConflictError("This is a Startup Flow session")
        return game

    def _owned(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, *, lock: bool = False
    ) -> GameSession:
        game = self._scrum_game(session_id, lock=lock)
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def _owned_team(
        self, team_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> tuple[Team, GameSession]:
        team = self._teams.get(team_id)
        if team is None:
            raise NotFoundError("Team not found")
        return team, self._owned(team.session_id, facilitator_id, lock=True)

    def _item(self, game: GameSession, item_id: uuid.UUID) -> BacklogItem:
        item = self._session.get(BacklogItem, item_id)
        if item is None or item.session_id != game.id:
            raise NotFoundError("Backlog item not found in this session")
        return item

    # ------------------------------------------------------------------ state

    def state(self, session_id: uuid.UUID, caller_id: uuid.UUID, role: str) -> ScrumStateOut:
        """Everything a LegoScrum page shows; players of the session read it too."""
        game = self._scrum_game(session_id)
        if role == ROLE_FACILITATOR:
            if game.facilitator_id != caller_id:
                raise ForbiddenError("This session belongs to another facilitator")
        else:
            participant = self._session.get(Participant, caller_id)
            if participant is None or participant.session_id != game.id:
                raise ForbiddenError("You are not a participant of this session")
        items = list(
            self._session.scalars(
                sa.select(BacklogItem)
                .where(BacklogItem.session_id == game.id)
                .order_by(BacklogItem.priority, BacklogItem.created_at)
            )
        )
        by_id = {item.id: item for item in items}
        teams = self._teams.list_for_session(game.id)
        planned = list(
            self._session.scalars(
                sa.select(SprintItem)
                .join(Team, Team.id == SprintItem.team_id)
                .where(Team.session_id == game.id)
                .order_by(SprintItem.sprint, SprintItem.created_at)
            )
        )
        backlog = []
        for item in items:
            mine = [row for row in planned if row.item_id == item.id]
            accepted = next((r for r in mine if r.status is SprintItemStatus.ACCEPTED), None)
            current = next(
                (
                    r
                    for r in mine
                    if r.status is SprintItemStatus.PLANNED and r.sprint == game.current_sprint
                ),
                None,
            )
            chosen = accepted or current
            backlog.append(
                BacklogItemOut(
                    id=item.id,
                    title=item.title,
                    story_points=item.story_points,
                    priority=item.priority,
                    status="accepted" if accepted else "planned" if current else "open",
                    team_id=chosen.team_id if chosen else None,
                    sprint=chosen.sprint if chosen else None,
                )
            )
        members = self._participants.members_by_team(game.id)
        team_out = []
        for team in teams:
            rows = [row for row in planned if row.team_id == team.id]
            current_rows = [row for row in rows if row.sprint == game.current_sprint]
            velocities = []
            for sprint in sorted({row.sprint for row in rows}):
                in_sprint = [row for row in rows if row.sprint == sprint]
                points = [(by_id[row.item_id].story_points, row.status) for row in in_sprint]
                velocities.append(
                    VelocityOut(
                        sprint=sprint,
                        planned_points=sum(p for p, _ in points),
                        accepted_points=velocity(points),
                        accepted_items=sum(
                            1 for row in in_sprint if row.status is SprintItemStatus.ACCEPTED
                        ),
                        notes=[note for row in in_sprint if (note := row.note)],
                    )
                )
            team_out.append(
                ScrumTeamOut(
                    team_id=team.id,
                    team_name=team.name,
                    members=len(members.get(team.id, [])),
                    capacity=team.capacity,
                    board_url=team.board_url,
                    items=[self._sprint_item_out(row, by_id[row.item_id]) for row in current_rows],
                    velocities=velocities,
                )
            )
        minutes = None
        if game.sprint_phase is not None and game.current_sprint is not None:
            minutes = phase_minutes(game.sprint_phase, game.current_sprint, game.sprint_count or 1)
        return ScrumStateOut(
            sprint_count=game.sprint_count or DEFAULT_SPRINTS,
            current_sprint=game.current_sprint,
            phase=game.sprint_phase,
            phase_minutes=minutes,
            timer_seconds_left=game.timer_seconds_left,
            paused=game.paused,
            status=game.status.value,
            board_url=game.board_url,
            backlog=backlog,
            teams=team_out,
        )

    @staticmethod
    def _sprint_item_out(row: SprintItem, item: BacklogItem) -> SprintItemOut:
        return SprintItemOut(
            id=row.id,
            item_id=item.id,
            title=item.title,
            story_points=item.story_points,
            sprint=row.sprint,
            status=row.status,
            note=row.note,
        )

    # ------------------------------------------------------------------ product backlog

    def _require_backlog_editable(self, game: GameSession) -> None:
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")
        if game.status is SessionStatus.RUNNING and game.sprint_phase is not SprintPhase.PLANNING:
            raise ConflictError("The product backlog changes in the lobby or during planning")

    def add_item(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: BacklogItemCreate
    ) -> None:
        game = self._owned(session_id, facilitator_id, lock=True)
        self._require_backlog_editable(game)
        last = self._session.scalar(
            sa.select(sa.func.max(BacklogItem.priority)).where(BacklogItem.session_id == game.id)
        )
        self._session.add(
            BacklogItem(
                session_id=game.id,
                title=body.title.strip(),
                story_points=body.story_points,
                priority=(last or 0) + 1,
            )
        )
        self._session.commit()

    def update_item(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        item_id: uuid.UUID,
        body: BacklogItemUpdate,
    ) -> None:
        game = self._owned(session_id, facilitator_id, lock=True)
        self._require_backlog_editable(game)
        item = self._item(game, item_id)
        if body.title is not None:
            item.title = body.title.strip()
        if body.story_points is not None:
            item.story_points = body.story_points
        if body.priority is not None:
            item.priority = body.priority
        self._session.commit()

    def delete_item(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, item_id: uuid.UUID
    ) -> None:
        game = self._owned(session_id, facilitator_id, lock=True)
        self._require_backlog_editable(game)
        item = self._item(game, item_id)
        used = self._session.scalar(
            sa.select(sa.func.count()).select_from(SprintItem).where(SprintItem.item_id == item.id)
        )
        if used:
            raise ConflictError("An item that was in a sprint stays in the backlog")
        self._session.delete(item)
        self._session.commit()

    # ------------------------------------------------------------------ teams and settings

    def set_capacity(self, team_id: uuid.UUID, facilitator_id: uuid.UUID, capacity: int) -> None:
        team, game = self._owned_team(team_id, facilitator_id)
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")
        team.capacity = capacity
        self._session.commit()

    def set_board_url(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, board_url: str | None
    ) -> None:
        game = self._owned(session_id, facilitator_id, lock=True)
        game.board_url = board_url
        self._session.commit()

    def set_team_board_url(
        self, team_id: uuid.UUID, facilitator_id: uuid.UUID, board_url: str | None
    ) -> GameSession:
        """The team's own whiteboard (after the supervisor's feedback); the session's link
        stays the shared fallback."""
        team, game = self._owned_team(team_id, facilitator_id)
        team.board_url = board_url
        self._session.commit()
        return game

    # ------------------------------------------------------------------ sprints

    def _start_phase(self, game: GameSession, phase: SprintPhase) -> None:
        game.sprint_phase = phase
        minutes = phase_minutes(phase, game.current_sprint or 1, game.sprint_count or 1)
        # During a pause the countdown stands still, so it starts from the moment of the pause.
        game.timer_ends_at = (game.paused_at or datetime.now(UTC)) + timedelta(minutes=minutes)

    def start(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """From the lobby to sprint 1, planning (UC-03 preconditions)."""
        game = self._owned(session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.LOBBY:
            raise ConflictError("The game has already started")
        teams = self._teams.list_for_session(game.id)
        if not teams:
            raise RuleViolationError("Add at least one team before starting")
        without_team = self._session.scalar(
            sa.select(sa.func.count())
            .select_from(Participant)
            .where(Participant.session_id == game.id, Participant.team_id.is_(None))
        )
        if without_team:
            noun = "participant has" if without_team == 1 else "participants have"
            raise RuleViolationError(f"{without_team} {noun} no team")
        if any(team.capacity is None for team in teams):
            raise RuleViolationError("Give every team a capacity before starting")
        items = self._session.scalar(
            sa.select(sa.func.count())
            .select_from(BacklogItem)
            .where(BacklogItem.session_id == game.id)
        )
        if not items:
            raise RuleViolationError("Write the product backlog before starting")
        game.status = SessionStatus.RUNNING
        game.started_at = datetime.now(UTC)
        game.current_sprint = 1
        game.current_day = 1  # the shared day counter: the sprint number
        self._start_phase(game, SprintPhase.PLANNING)
        self._session.commit()
        return game

    def _running(self, game: GameSession, phase: SprintPhase) -> None:
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is not running")
        if game.sprint_phase is not phase:
            raise ConflictError(f"This is done during {phase.value}")

    def plan(self, team_id: uuid.UUID, facilitator_id: uuid.UUID, item_id: uuid.UUID) -> None:
        """Move a backlog item into the team's sprint, up to its capacity (US-29)."""
        team, game = self._owned_team(team_id, facilitator_id)
        self._running(game, SprintPhase.PLANNING)
        item = self._item(game, item_id)
        rows = list(
            self._session.scalars(sa.select(SprintItem).where(SprintItem.item_id == item.id))
        )
        if any(row.status is SprintItemStatus.ACCEPTED for row in rows):
            raise RuleViolationError("This item was accepted in an earlier sprint")
        if any(row.sprint == game.current_sprint for row in rows):
            raise RuleViolationError("This item is already in a sprint")
        planned = self._session.scalar(
            sa.select(sa.func.count())
            .select_from(SprintItem)
            .where(SprintItem.team_id == team.id, SprintItem.sprint == game.current_sprint)
        )
        capacity = team.capacity or 0
        if (planned or 0) >= capacity:
            raise RuleViolationError(f"Capacity {capacity} reached")
        self._session.add(
            SprintItem(team_id=team.id, item_id=item.id, sprint=game.current_sprint or 1)
        )
        self._session.commit()

    def unplan(self, team_id: uuid.UUID, facilitator_id: uuid.UUID, item_id: uuid.UUID) -> None:
        """Take an item out of the team's sprint again during planning."""
        team, game = self._owned_team(team_id, facilitator_id)
        self._running(game, SprintPhase.PLANNING)
        row = self._session.scalars(
            sa.select(SprintItem).where(
                SprintItem.team_id == team.id,
                SprintItem.item_id == item_id,
                SprintItem.sprint == game.current_sprint,
            )
        ).first()
        if row is None:
            raise NotFoundError("The item is not in this team's sprint")
        self._session.delete(row)
        self._session.commit()

    def review(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        sprint_item_id: uuid.UUID,
        *,
        accepted: bool,
        note: str | None,
    ) -> None:
        """The Product Owner accepts or rejects an item at the review (UC-03 step 4)."""
        game = self._owned(session_id, facilitator_id, lock=True)
        self._running(game, SprintPhase.REVIEW)
        row = self._session.get(SprintItem, sprint_item_id)
        team = self._teams.get(row.team_id) if row is not None else None
        if row is None or team is None or team.session_id != game.id:
            raise NotFoundError("Sprint item not found in this session")
        if row.sprint != game.current_sprint:
            raise ConflictError("Only items of the current sprint are reviewed")
        row.status = SprintItemStatus.ACCEPTED if accepted else SprintItemStatus.REJECTED
        row.note = note.strip() if note and note.strip() else None
        row.reviewed_at = datetime.now(UTC)
        self._session.commit()

    def next_phase(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """Planning, sprinting, review, retrospective, then the next sprint or the end.

        Leaving the review marks the items she did not review as rejected: they were not
        accepted, so they go back to the product backlog (UC-03 4a).
        """
        game = self._owned(session_id, facilitator_id, lock=True)
        if game.status is not SessionStatus.RUNNING or game.sprint_phase is None:
            raise ConflictError("The game is not running")
        if game.sprint_phase is SprintPhase.REVIEW:
            now = datetime.now(UTC)
            open_rows = self._session.scalars(
                sa.select(SprintItem)
                .join(Team, Team.id == SprintItem.team_id)
                .where(
                    Team.session_id == game.id,
                    SprintItem.sprint == game.current_sprint,
                    SprintItem.status == SprintItemStatus.PLANNED,
                )
            )
            for row in open_rows:
                row.status = SprintItemStatus.REJECTED
                row.reviewed_at = now
        position = PHASES.index(game.sprint_phase)
        if position < len(PHASES) - 1:
            self._start_phase(game, PHASES[position + 1])
        elif (game.current_sprint or 1) < (game.sprint_count or DEFAULT_SPRINTS):
            sprint = (game.current_sprint or 1) + 1
            game.current_sprint = sprint
            game.current_day = sprint
            self._start_phase(game, SprintPhase.PLANNING)
        else:
            game.status = SessionStatus.FINISHED
            game.finished_at = datetime.now(UTC)
            game.sprint_phase = None
            game.timer_ends_at = None
            game.paused_at = None
        self._session.commit()
        return game
