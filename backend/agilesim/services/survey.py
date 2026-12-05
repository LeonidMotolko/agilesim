"""The confidence survey (US-25): one question, 1 to 5, before and after the game.

The player answers "pre" while the game has not finished and "post" once it has. The facilitator
sees the paired answers under display names only and can download them as CSV.
"""

import csv
import io
import uuid

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from agilesim.core.errors import ConflictError, ForbiddenError, NotFoundError
from agilesim.db.enums import SessionStatus, SurveyPhase
from agilesim.db.models import GameSession, Participant, SurveyResponse
from agilesim.schemas.admin import MySurveyOut, SurveyAnswer, SurveyResultsOut, SurveyRow
from agilesim.services.export import csv_safe, file_stem


class SurveyService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _participant(self, participant_id: uuid.UUID) -> tuple[Participant, GameSession]:
        participant = self._session.get(Participant, participant_id)
        game = self._session.get(GameSession, participant.session_id) if participant else None
        if participant is None or game is None:
            raise NotFoundError("Participant not found")
        return participant, game

    def _answers(self, participant_id: uuid.UUID) -> dict[SurveyPhase, int]:
        rows = self._session.execute(
            sa.select(SurveyResponse.phase, SurveyResponse.confidence).where(
                SurveyResponse.participant_id == participant_id
            )
        )
        answers: dict[SurveyPhase, int] = {}
        for phase, confidence in rows:
            answers[phase] = confidence
        return answers

    @staticmethod
    def _open_phase(game: GameSession, answers: dict[SurveyPhase, int]) -> SurveyPhase | None:
        phase = SurveyPhase.POST if game.status is SessionStatus.FINISHED else SurveyPhase.PRE
        return None if phase in answers else phase

    def mine(self, participant_id: uuid.UUID) -> MySurveyOut:
        _, game = self._participant(participant_id)
        answers = self._answers(participant_id)
        open_phase = self._open_phase(game, answers)
        return MySurveyOut(
            pre=answers.get(SurveyPhase.PRE),
            post=answers.get(SurveyPhase.POST),
            open_phase=open_phase.value if open_phase else None,
        )

    def answer(self, participant_id: uuid.UUID, body: SurveyAnswer) -> MySurveyOut:
        participant, game = self._participant(participant_id)
        phase = SurveyPhase(body.phase)
        expected = SurveyPhase.POST if game.status is SessionStatus.FINISHED else SurveyPhase.PRE
        if phase is not expected:
            when = "after the game" if phase is SurveyPhase.POST else "before the game ends"
            raise ConflictError(f"This question is answered {when}")
        try:
            self._session.add(
                SurveyResponse(
                    participant_id=participant.id, phase=phase, confidence=body.confidence
                )
            )
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("You have already answered this question") from exc
        return self.mine(participant_id)

    # ------------------------------------------------------------------ facilitator

    def _owned(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        game = self._session.get(GameSession, session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def _rows(self, game: GameSession) -> list[SurveyRow]:
        pre = aliased(SurveyResponse)
        post = aliased(SurveyResponse)
        rows = self._session.execute(
            sa.select(Participant.display_name, pre.confidence, post.confidence)
            .outerjoin(
                pre, sa.and_(pre.participant_id == Participant.id, pre.phase == SurveyPhase.PRE)
            )
            .outerjoin(
                post,
                sa.and_(post.participant_id == Participant.id, post.phase == SurveyPhase.POST),
            )
            .where(Participant.session_id == game.id)
            .order_by(Participant.display_name)
        )
        return [SurveyRow(display_name=name, pre=a, post=b) for name, a, b in rows]

    def results(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> SurveyResultsOut:
        rows = self._rows(self._owned(session_id, facilitator_id))
        pre = [row.pre for row in rows if row.pre is not None]
        post = [row.post for row in rows if row.post is not None]
        return SurveyResultsOut(
            answers=rows,
            paired=sum(1 for row in rows if row.pre is not None and row.post is not None),
            mean_pre=round(sum(pre) / len(pre), 2) if pre else None,
            mean_post=round(sum(post) / len(post), 2) if post else None,
        )

    def csv(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> tuple[str, str]:
        game = self._owned(session_id, facilitator_id)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(("display_name", "pre", "post"))
        for row in self._rows(game):
            writer.writerow(
                [
                    csv_safe(row.display_name),
                    "" if row.pre is None else row.pre,
                    "" if row.post is None else row.post,
                ]
            )
        return f"{file_stem(game, 'survey')}.csv", buffer.getvalue()
