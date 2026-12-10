"""Administration (US-28): facilitator accounts and the deletion of personal data.

An administrator is a facilitator whose e-mail is listed in ``AGILESIM_ADMIN_EMAILS``. She can
switch accounts off (a disabled facilitator cannot sign in, and her old tokens stop working),
delete one participant (the survey answers go, the log keeps the moves without the name: the
foreign keys set the actor to NULL) and delete a finished session completely.

She also keeps the scenario templates consistent: an edit of card titles, card values or event
texts never changes a stored template. It is saved as the next version (0016), new sessions start
from the latest one, and sessions that already exist keep theirs, so their money does not move.
"""

import uuid
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agilesim.config import Settings
from agilesim.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
)
from agilesim.db.base import Base
from agilesim.db.enums import SessionStatus, StageKind
from agilesim.db.models import (
    Facilitator,
    GameSession,
    Participant,
    Scenario,
    ScenarioCard,
    ScenarioCardWork,
    ScenarioEvent,
    ScenarioStage,
    SurveyResponse,
    Team,
)
from agilesim.schemas.admin import (
    FacilitatorAdminOut,
    ParticipantAdminOut,
    SessionAdminOut,
    TemplateCardOut,
    TemplateEdit,
    TemplateEventOut,
    TemplateOut,
    TemplateSummaryOut,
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

    # ------------------------------------------------------------------ templates

    def _latest(self, code: str) -> Scenario:
        scenario = self._session.scalars(
            sa.select(Scenario)
            .where(Scenario.code == code)
            .order_by(Scenario.version.desc())
            .limit(1)
        ).one_or_none()
        if scenario is None:
            raise NotFoundError("Template not found")
        return scenario

    def templates(self, admin_id: uuid.UUID) -> list[TemplateSummaryOut]:
        """The latest version of every template, with the number of sessions played on it."""
        self._require_admin(admin_id)
        codes = self._session.scalars(sa.select(Scenario.code).distinct().order_by(Scenario.code))
        out: list[TemplateSummaryOut] = []
        for code in codes.all():
            scenario = self._latest(code)
            cards = self._session.scalar(
                sa.select(sa.func.count())
                .select_from(ScenarioCard)
                .where(ScenarioCard.scenario_id == scenario.id)
            )
            events = self._session.scalar(
                sa.select(sa.func.count())
                .select_from(ScenarioEvent)
                .where(ScenarioEvent.scenario_id == scenario.id)
            )
            sessions = self._session.scalar(
                sa.select(sa.func.count())
                .select_from(GameSession)
                .join(Scenario, Scenario.id == GameSession.scenario_id)
                .where(Scenario.code == code)
            )
            out.append(
                TemplateSummaryOut(
                    code=code,
                    name=scenario.name,
                    kind=scenario.kind,
                    version=scenario.version,
                    cards=int(cards or 0),
                    events=int(events or 0),
                    sessions=int(sessions or 0),
                )
            )
        return out

    def template(self, admin_id: uuid.UUID, code: str) -> TemplateOut:
        self._require_admin(admin_id)
        return self._template_out(self._latest(code))

    def _template_out(self, scenario: Scenario) -> TemplateOut:
        stages = self._session.scalars(
            sa.select(ScenarioStage)
            .where(ScenarioStage.scenario_id == scenario.id)
            .order_by(ScenarioStage.position)
        ).all()
        stage_codes = {stage.id: stage.code for stage in stages}
        work: dict[uuid.UUID, dict[str, int]] = {}
        for row in self._session.scalars(
            sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_id == scenario.id)
        ):
            work.setdefault(row.scenario_card_id, {})[stage_codes[row.stage_id]] = row.squares
        cards = self._session.scalars(
            sa.select(ScenarioCard)
            .where(ScenarioCard.scenario_id == scenario.id)
            .order_by(ScenarioCard.number)
        ).all()
        events = self._session.scalars(
            sa.select(ScenarioEvent)
            .where(ScenarioEvent.scenario_id == scenario.id)
            .order_by(ScenarioEvent.day, ScenarioEvent.code)
        ).all()
        return TemplateOut(
            code=scenario.code,
            name=scenario.name,
            kind=scenario.kind,
            version=scenario.version,
            stages=[stage.code for stage in stages if stage.kind is StageKind.WORK],
            cards=[
                TemplateCardOut(
                    number=card.number,
                    title=card.title,
                    value=float(card.value),
                    is_emergency=card.is_emergency,
                    start_stage=card.start_stage_code,
                    work=work.get(card.id, {}),
                )
                for card in cards
            ],
            events=[
                TemplateEventOut(
                    code=event.code,
                    day=event.day,
                    title=event.title,
                    description=event.description,
                    effect=event.effect,
                )
                for event in events
            ],
        )

    def edit_template(self, admin_id: uuid.UUID, code: str, body: TemplateEdit) -> TemplateOut:
        """Save the edits as the next version of the template; nothing stored is changed.

        The rules of the game (stages, work squares, start board, event effects) are copied as
        they are: only names, card titles and values and the texts of the event cards change.
        An edit with no difference saves no version.
        """
        self._require_admin(admin_id)
        latest = self._latest(code)
        if body.version != latest.version:
            raise ConflictError(
                f"The template changed meanwhile: version {latest.version} is the latest; "
                "reload it and edit again"
            )
        cards = {
            card.number: card
            for card in self._session.scalars(
                sa.select(ScenarioCard).where(ScenarioCard.scenario_id == latest.id)
            )
        }
        events = {
            event.code: event
            for event in self._session.scalars(
                sa.select(ScenarioEvent).where(ScenarioEvent.scenario_id == latest.id)
            )
        }
        card_edits: dict[int, tuple[str, Decimal]] = {}
        for edit in body.cards:
            if edit.number not in cards:
                raise RuleViolationError(f"Card ID-{edit.number} is not in the template")
            if edit.number in card_edits:
                raise RuleViolationError(f"Card ID-{edit.number} is listed twice")
            card_edits[edit.number] = (edit.title.strip(), Decimal(str(round(edit.value, 2))))
        event_edits: dict[str, tuple[str, str]] = {}
        for edit in body.events:
            if edit.code not in events:
                raise RuleViolationError(f"Event {edit.code} is not in the template")
            if edit.code in event_edits:
                raise RuleViolationError(f"Event {edit.code} is listed twice")
            event_edits[edit.code] = (edit.title.strip(), edit.description.strip())
        name = body.name.strip() if body.name is not None else latest.name

        changed = (
            name != latest.name
            or any(
                (cards[number].title, cards[number].value) != edit
                for number, edit in card_edits.items()
            )
            or any(
                (events[code].title, events[code].description) != edit
                for code, edit in event_edits.items()
            )
        )
        if not changed:
            return self._template_out(latest)

        try:
            scenario = self._save_version(latest, name, cards, events, card_edits, event_edits)
        except IntegrityError as exc:  # another administrator saved the same version first
            self._session.rollback()
            raise ConflictError("The template changed meanwhile; reload it and edit again") from exc
        return self._template_out(scenario)

    def _save_version(
        self,
        latest: Scenario,
        name: str,
        cards: dict[int, ScenarioCard],
        events: dict[str, ScenarioEvent],
        card_edits: dict[int, tuple[str, Decimal]],
        event_edits: dict[str, tuple[str, str]],
    ) -> Scenario:
        scenario = _copy(latest, version=latest.version + 1, name=name)
        self._session.add(scenario)
        self._session.flush()
        stage_ids: dict[uuid.UUID, uuid.UUID] = {}
        for stage in self._session.scalars(
            sa.select(ScenarioStage).where(ScenarioStage.scenario_id == latest.id)
        ):
            new_stage = _copy(stage, scenario_id=scenario.id)
            stage_ids[stage.id] = new_stage.id
            self._session.add(new_stage)
        card_ids: dict[uuid.UUID, uuid.UUID] = {}
        for card in cards.values():
            title, value = card_edits.get(card.number, (card.title, card.value))
            new_card = _copy(card, scenario_id=scenario.id, title=title, value=value)
            card_ids[card.id] = new_card.id
            self._session.add(new_card)
        for event in events.values():
            title, description = event_edits.get(event.code, (event.title, event.description))
            self._session.add(
                _copy(event, scenario_id=scenario.id, title=title, description=description)
            )
        self._session.flush()
        for row in self._session.scalars(
            sa.select(ScenarioCardWork).where(ScenarioCardWork.scenario_id == latest.id)
        ).all():
            self._session.add(
                _copy(
                    row,
                    scenario_id=scenario.id,
                    scenario_card_id=card_ids[row.scenario_card_id],
                    stage_id=stage_ids[row.stage_id],
                )
            )
        self._session.commit()
        return scenario


def _copy[T: Base](row: T, **changes: Any) -> T:
    """A new row with the column values of ``row`` (a new id, a fresh created_at) and changes."""
    values = {
        column.key: getattr(row, column.key)
        for column in sa.inspect(type(row)).column_attrs
        if column.key != "created_at"
    }
    if "id" in values:
        values["id"] = uuid.uuid4()
    values.update(changes)
    return type(row)(**values)
