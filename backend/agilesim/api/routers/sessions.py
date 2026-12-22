"""Sessions, teams and joining: the lobby part of the game."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Path, status

from agilesim.api.deps import (
    CurrentFacilitator,
    CurrentParticipant,
    CurrentPrincipal,
    SessionServiceDep,
)
from agilesim.core.constants import JOIN_CODE_LENGTH, ROLE_FACILITATOR
from agilesim.core.errors import ForbiddenError
from agilesim.schemas.game import CaptainRequest, CaptainVoteRequest
from agilesim.schemas.sessions import (
    JoinRequest,
    JoinResponse,
    ParticipantOut,
    RejoinRequest,
    SessionCreate,
    SessionOut,
    SessionSettingsUpdate,
    TeamAssignment,
    TeamCreate,
    TeamOut,
    TimerRequest,
)

router = APIRouter(tags=["sessions"])


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(
    body: SessionCreate, facilitator: CurrentFacilitator, service: SessionServiceDep
) -> SessionOut:
    """Create a Startup Flow session; the response carries the join code for the players."""
    game = service.create(
        facilitator.id,
        body.name,
        body.lead_time_convention,
        body.cycle_time_definition,
        emergency_penalty=body.emergency_penalty,
        dev_bonus_capped=body.dev_bonus_capped,
        ai_free_text=body.ai_free_text,
        total_days=body.total_days,
        **(
            {"sprint_count": body.sprint_count}
            if body.template == "legoscrum"
            else {"retro_after_day": body.retro_after_day, "retro_minutes": body.retro_minutes}
        ),
    )
    return SessionOut.model_validate(game)


@router.get("/sessions")
def list_sessions(facilitator: CurrentFacilitator, service: SessionServiceDep) -> list[SessionOut]:
    """The sessions of the calling facilitator, newest first."""
    return [SessionOut.model_validate(g) for g in service.list_for_facilitator(facilitator.id)]


@router.get("/sessions/{session_id}")
def get_session(
    session_id: uuid.UUID, caller: CurrentPrincipal, service: SessionServiceDep
) -> SessionOut:
    """One session; visible to its facilitator and to its players."""
    if caller.role == ROLE_FACILITATOR:
        return SessionOut.model_validate(service.owned(session_id, caller.id))
    if service.participant_session_id(caller.id) != session_id:
        raise ForbiddenError("You are not a player of this session")
    return SessionOut.model_validate(service.get(session_id))


@router.post("/sessions/{session_id}/teams", status_code=status.HTTP_201_CREATED)
def create_team(
    session_id: uuid.UUID,
    body: TeamCreate,
    facilitator: CurrentFacilitator,
    service: SessionServiceDep,
) -> TeamOut:
    """Add a team to a session."""
    return service.team_out(service.add_team(session_id, facilitator.id, body.name))


@router.get("/sessions/{session_id}/teams")
def list_teams(
    session_id: uuid.UUID, caller: CurrentPrincipal, service: SessionServiceDep
) -> list[TeamOut]:
    """Teams of a session with each team's day, captain and votes; visible to its facilitator
    and to its players."""
    if caller.role == ROLE_FACILITATOR:
        service.owned(session_id, caller.id)
        return service.team_outs(session_id)
    if service.participant_session_id(caller.id) != session_id:
        raise ForbiddenError("You are not a player of this session")
    return service.team_outs(session_id, viewer_id=caller.id)


@router.post("/teams/{team_id}/captain-vote")
def vote_captain(
    team_id: uuid.UUID,
    body: CaptainVoteRequest,
    player: CurrentParticipant,
    service: SessionServiceDep,
) -> TeamOut:
    """Vote for a member of your team as captain; voting again changes your vote. The member
    with the most votes is the captain (a tie: the member who joined first)."""
    return service.vote_captain(team_id, player.id, body.participant_id)


@router.put("/sessions/{session_id}/teams/{team_id}/captain")
def set_captain(
    session_id: uuid.UUID,
    team_id: uuid.UUID,
    body: CaptainRequest,
    facilitator: CurrentFacilitator,
    service: SessionServiceDep,
) -> TeamOut:
    """Set the team's captain (an override of the vote), or hand the choice back to the vote
    with ``participant_id: null``."""
    return service.set_captain(session_id, team_id, facilitator.id, body.participant_id)


# Letters and digits only: anything else (a NUL byte made the lookup fail with a 500) is a 422.
JoinCodePath = Annotated[
    str, Path(min_length=JOIN_CODE_LENGTH, max_length=JOIN_CODE_LENGTH, pattern=r"^[A-Za-z0-9]+$")
]


@router.get("/join/{join_code}/teams")
def teams_by_join_code(join_code: JoinCodePath, service: SessionServiceDep) -> list[TeamOut]:
    """Teams a player can choose from before joining (public, needs only the join code; no
    player names)."""
    return service.teams_by_join_code(join_code)


@router.post("/join", status_code=status.HTTP_201_CREATED)
def join(body: JoinRequest, service: SessionServiceDep) -> JoinResponse:
    """Join a session with its code; returns an access token and a rejoin token."""
    return service.join(body)


@router.post("/rejoin")
def rejoin(body: RejoinRequest, service: SessionServiceDep) -> JoinResponse:
    """Get a new access token with the rejoin token, for example after a page reload."""
    return service.rejoin(body.rejoin_token)


@router.get("/sessions/{session_id}/participants")
def list_participants(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: SessionServiceDep
) -> list[ParticipantOut]:
    """Everybody who joined the session, with their team (null: not assigned yet)."""
    participants = service.list_participants(session_id, facilitator.id)
    return [ParticipantOut.model_validate(p) for p in participants]


@router.put("/sessions/{session_id}/participants/{participant_id}/team")
def assign_team(
    session_id: uuid.UUID,
    participant_id: uuid.UUID,
    body: TeamAssignment,
    facilitator: CurrentFacilitator,
    service: SessionServiceDep,
) -> ParticipantOut:
    """The facilitator puts a participant into a team or moves them (US-03)."""
    participant = service.assign_team(session_id, facilitator.id, participant_id, body.team_id)
    return ParticipantOut.model_validate(participant)


@router.patch("/sessions/{session_id}/settings")
def update_settings(
    session_id: uuid.UUID,
    body: SessionSettingsUpdate,
    facilitator: CurrentFacilitator,
    service: SessionServiceDep,
) -> SessionOut:
    """Change a setting: the AI opt-in for typed text (US-23) and the retrospective at any time,
    the number of days in the lobby."""
    game = service.update_settings(
        session_id, facilitator.id, changes=body.model_dump(exclude_unset=True)
    )
    return SessionOut.model_validate(game)


@router.post("/sessions/{session_id}/timer")
def set_timer(
    session_id: uuid.UUID,
    body: TimerRequest,
    facilitator: CurrentFacilitator,
    service: SessionServiceDep,
) -> SessionOut:
    """Set the advisory timer of the whole game for everybody (0 to 240 minutes; 0 stops it).
    Set in the lobby it starts with the game; set while the game runs it starts now (Q14)."""
    return SessionOut.model_validate(service.set_timer(session_id, facilitator.id, body.minutes))


@router.get("/participants/me")
def me(participant: CurrentParticipant, service: SessionServiceDep) -> ParticipantOut:
    """The calling player: a player who joined without a team learns here when they get one."""
    return ParticipantOut.model_validate(service.me(participant.id))
