"""Administration (US-28) and the confidence survey (US-25)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from agilesim.api.deps import (
    AdminServiceDep,
    CurrentFacilitator,
    CurrentParticipant,
    SurveyServiceDep,
)
from agilesim.schemas.admin import (
    ActiveRequest,
    FacilitatorAdminOut,
    MySurveyOut,
    ParticipantAdminOut,
    SessionAdminOut,
    SurveyAnswer,
    SurveyResultsOut,
    TemplateEdit,
    TemplateOut,
    TemplateSummaryOut,
)

router = APIRouter(tags=["admin and survey"])

# A template code ("startup-flow"); anything else, such as a NUL byte, is a 422, not a 500.
TemplateCodePath = Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/admin/facilitators")
def list_facilitators(
    facilitator: CurrentFacilitator, service: AdminServiceDep
) -> list[FacilitatorAdminOut]:
    """Every facilitator account with its number of sessions (administrators only)."""
    return service.facilitators(facilitator.id)


@router.put("/admin/facilitators/{facilitator_id}/active")
def set_facilitator_active(
    facilitator_id: uuid.UUID,
    body: ActiveRequest,
    facilitator: CurrentFacilitator,
    service: AdminServiceDep,
) -> FacilitatorAdminOut:
    """Switch an account off (it can no longer sign in) or on again."""
    return service.set_active(facilitator.id, facilitator_id, active=body.active)


@router.get("/admin/sessions")
def list_all_sessions(
    facilitator: CurrentFacilitator, service: AdminServiceDep
) -> list[SessionAdminOut]:
    """Every session of the platform, newest first (administrators only)."""
    return service.sessions(facilitator.id)


@router.get("/admin/sessions/{session_id}/participants")
def list_session_participants(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: AdminServiceDep
) -> list[ParticipantAdminOut]:
    """The participants of a session, to find the one who asked for deletion."""
    return service.participants(facilitator.id, session_id)


@router.delete("/admin/participants/{participant_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_participant(
    participant_id: uuid.UUID, facilitator: CurrentFacilitator, service: AdminServiceDep
) -> Response:
    """Delete a participant's name and survey answers; the log keeps the moves without a name."""
    service.delete_participant(facilitator.id, participant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/admin/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: AdminServiceDep
) -> Response:
    """Delete a finished session with everything in it."""
    service.delete_session(facilitator.id, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/templates")
def list_templates(
    facilitator: CurrentFacilitator, service: AdminServiceDep
) -> list[TemplateSummaryOut]:
    """The latest version of every scenario template (administrators only)."""
    return service.templates(facilitator.id)


@router.get("/admin/templates/{code}")
def get_template(
    code: TemplateCodePath, facilitator: CurrentFacilitator, service: AdminServiceDep
) -> TemplateOut:
    """The cards and event cards of the latest version of a template."""
    return service.template(facilitator.id, code)


@router.put("/admin/templates/{code}")
def edit_template(
    code: TemplateCodePath,
    body: TemplateEdit,
    facilitator: CurrentFacilitator,
    service: AdminServiceDep,
) -> TemplateOut:
    """Save edited card titles and values or event texts as the next version of the template.

    New sessions start from the new version; existing sessions keep the version they began with.
    """
    return service.edit_template(facilitator.id, code, body)


# --------------------------------------------------------------------------- survey (US-25)


@router.get("/participants/me/survey")
def my_survey(participant: CurrentParticipant, service: SurveyServiceDep) -> MySurveyOut:
    """The player's answers and the question she can answer now."""
    return service.mine(participant.id)


@router.post("/participants/me/survey", status_code=status.HTTP_201_CREATED)
def answer_survey(
    body: SurveyAnswer, participant: CurrentParticipant, service: SurveyServiceDep
) -> MySurveyOut:
    """Answer the confidence question: "pre" before the game ends, "post" after it."""
    return service.answer(participant.id, body)


@router.get("/sessions/{session_id}/survey")
def survey_results(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: SurveyServiceDep
) -> SurveyResultsOut:
    """The paired answers under display names, with the means before and after."""
    return service.results(session_id, facilitator.id)


@router.get(
    "/sessions/{session_id}/survey.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def survey_csv(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: SurveyServiceDep
) -> Response:
    """The paired answers as CSV (display_name, pre, post)."""
    filename, content = service.csv(session_id, facilitator.id)
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(content="﻿" + content, media_type="text/csv; charset=utf-8", headers=headers)
