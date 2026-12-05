"""Administration (US-28): facilitator accounts and the deletion of personal data.

An administrator is a facilitator whose e-mail is listed in ``AGILESIM_ADMIN_EMAILS``. She can
switch accounts off (a disabled facilitator cannot sign in, and her old tokens stop working),
delete one participant (the survey answers go, the log keeps the moves without the name: the
foreign keys set the actor to NULL) and delete a finished session completely.
"""

import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Session

from agilesim.config import Settings
from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError
from agilesim.db.enums import SessionStatus
from agilesim.db.models import Facilitator, GameSession, Participant, SurveyResponse, Team
from agilesim.schemas.admin import (
    FacilitatorAdminOut,
    ParticipantAdminOut,
    SessionAdminOut,
)
from agilesim.schemas.auth import MeOut


class AdminService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    def me(self, facilitator_id: uuid.UUID) -> MeOut:
        facilitator = self._session.get(Facilitator, facilitator_id)
        if facilitator is None:
            raise NotFoundError("Account not found")
        return MeOut(
            id=str(facilitator.id),
            display_name=facilitator.display_name,
            email=facilitator.email,
            is_admin=self._settings.is_admin(facilitator.email),
        )

    def _require_admin(self, facilitator_id: uuid.UUID) -> Facilitator:
        facilitator = self._session.get(Facilitator, facilitator_id)
        if facilitator is None or not self._settings.is_admin(facilitator.email):
            raise ForbiddenError("Only an administrator can do this")
        return facilitator

    # ------------------------------------------------------------------ accounts

    def facilitators(self, admin_id: uuid.UUID) -> list[FacilitatorAdminOut]:
        self._require_admin(admin_id)
        sessions = (
            sa.select(sa.func.count())
            .select_from(GameSession)
            .where(GameSession.facilitator_id == Facilitator.id)
            .scalar_subquery()
        )
        rows = self._session.execute(
            sa.select(Facilitator, sessions).order_by(Facilitator.created_at)
        )
        return [
            FacilitatorAdminOut(
                id=facilitator.id,
                display_name=facilitator.display_name,
                email=facilitator.email,
                is_active=facilitator.is_active,
                is_admin=self._settings.is_admin(facilitator.email),
                created_at=facilitator.created_at,
                sessions=int(count or 0),
            )
            for facilitator, count in rows
        ]

    def set_active(
        self, admin_id: uuid.UUID, facilitator_id: uuid.UUID, *, active: bool
    ) -> FacilitatorAdminOut:
        admin = self._require_admin(admin_id)
        if facilitator_id == admin.id and not active:
            raise ConflictError("You cannot switch off your own account")
        facilitator = self._session.get(Facilitator, facilitator_id)
        if facilitator is None:
            raise NotFoundError("Account not found")
        facilitator.is_active = active
        self._session.commit()
        return next(item for item in self.facilitators(admin_id) if item.id == facilitator.id)

    # ------------------------------------------------------------------ sessions and data

    def sessions(self, admin_id: uuid.UUID) -> list[SessionAdminOut]:
        self._require_admin(admin_id)
        participants = (
            sa.select(sa.func.count())
            .select_from(Participant)
            .where(Participant.session_id == GameSession.id)
            .scalar_subquery()
        )
        rows = self._session.execute(
            sa.select(GameSession, Facilitator.display_name, participants)
            .join(Facilitator, Facilitator.id == GameSession.facilitator_id)
            .order_by(GameSession.created_at.desc())
        )
        return [
            SessionAdminOut(
                id=game.id,
                name=game.name,
                join_code=game.join_code,
                status=game.status,
                facilitator_name=name,
                participants=int(count or 0),
                created_at=game.created_at,
            )
            for game, name, count in rows
        ]

    def participants(self, admin_id: uuid.UUID, session_id: uuid.UUID) -> list[ParticipantAdminOut]:
        self._require_admin(admin_id)
        answers = (
            sa.select(sa.func.count())
            .select_from(SurveyResponse)
            .where(SurveyResponse.participant_id == Participant.id)
            .scalar_subquery()
        )
        rows = self._session.execute(
            sa.select(Participant, Team.name, answers)
            .outerjoin(Team, Team.id == Participant.team_id)
            .where(Participant.session_id == session_id)
            .order_by(Participant.display_name)
        )
        return [
            ParticipantAdminOut(
                id=participant.id,
                display_name=participant.display_name,
                team_name=team_name,
                survey_answers=int(count or 0),
            )
            for participant, team_name, count in rows
        ]

    def delete_participant(self, admin_id: uuid.UUID, participant_id: uuid.UUID) -> None:
        """Remove a participant on request: the name and the survey answers are deleted, the
        moves stay in the log without a name (the foreign keys set the actor to NULL)."""
        self._require_admin(admin_id)
        participant = self._session.get(Participant, participant_id)
        if participant is None:
            raise NotFoundError("Participant not found")
        self._session.delete(participant)
        self._session.commit()

    def delete_session(self, admin_id: uuid.UUID, session_id: uuid.UUID) -> None:
        """Delete a finished session with its teams, players, cards, logs and drafts."""
        self._require_admin(admin_id)
        game = self._session.get(GameSession, session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.status is not SessionStatus.FINISHED:
            raise ConflictError("Only a finished session can be deleted")
        self._session.execute(sa.delete(GameSession).where(GameSession.id == game.id))
        self._session.commit()
