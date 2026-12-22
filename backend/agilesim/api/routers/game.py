"""The game itself: day control, board, dice, points, moves and results."""

import uuid

from fastapi import APIRouter, Response

from agilesim.api.deps import (
    CurrentFacilitator,
    CurrentParticipant,
    CurrentPrincipal,
    ExportServiceDep,
    GameServiceDep,
    StepServiceDep,
)
from agilesim.core.errors import GoneError
from agilesim.schemas.game import (
    BoardOut,
    CardFlowOut,
    CardOut,
    CorrectionRequest,
    DashboardTeamOut,
    DiceOut,
    DiceRequest,
    HelpOpenedOut,
    MoveOut,
    MoveRequest,
    NextDayRequest,
    RoundOut,
    SpendOut,
    SpendRequest,
    StepOut,
    TeamResultOut,
    VersionOut,
    WipLimitsRequest,
)
from agilesim.schemas.sessions import PauseRequest, SessionOut

router = APIRouter(tags=["game"])


@router.post("/sessions/{session_id}/start")
def start_game(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> SessionOut:
    """Deal the cards, pull the five most valuable ones for every team and open day 1."""
    return SessionOut.model_validate(service.start(session_id, facilitator.id))


@router.post("/sessions/{session_id}/next-day", status_code=410, include_in_schema=False)
def next_day_gone(session_id: uuid.UUID, facilitator: CurrentFacilitator) -> None:
    """Gone since every team plays at its own pace (0017)."""
    raise GoneError(
        "Each team now closes its own day: POST /v1/teams/{team_id}/next-day "
        "with the team's expected_day"
    )


@router.post("/teams/{team_id}/next-day")
def close_team_day(
    team_id: uuid.UUID, body: NextDayRequest, caller: CurrentPrincipal, service: GameServiceDep
) -> BoardOut:
    """Close the team's day: its captain, or the facilitator (who may ``force`` it past the
    conditions). After the last day the team has finished; the game ends when every team has.
    """
    return service.close_day(team_id, caller.id, caller.role, body)


@router.post("/sessions/{session_id}/finish")
def finish_game(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> SessionOut:
    """End the game for every team now."""
    return SessionOut.model_validate(service.finish(session_id, facilitator.id))


@router.post("/sessions/{session_id}/wip-limits")
def set_wip_limits(
    session_id: uuid.UUID,
    body: WipLimitsRequest,
    facilitator: CurrentFacilitator,
    service: GameServiceDep,
) -> SessionOut:
    """Switch the WIP limits on or off on any day; the first switch-on starts Round 2 of every
    team on its own day."""
    game = service.set_wip_limits(session_id, facilitator.id, enabled=body.enabled)
    return SessionOut.model_validate(game)


@router.get("/sessions/{session_id}/results")
def session_results(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> list[TeamResultOut]:
    """Cards done, money earned, average Lead Time and rank of every team."""
    return service.results(session_id, facilitator.id)


@router.get("/sessions/{session_id}/dashboard")
def dashboard(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> list[DashboardTeamOut]:
    """All teams at a glance: cards per column with WIP counters, blocks, Done and money (US-21)."""
    return service.dashboard(session_id, facilitator.id)


@router.get("/sessions/{session_id}/version")
def session_version(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> VersionOut:
    """A small value that changes with every change of the session: poll it, reload on change."""
    return service.session_version(session_id, facilitator.id)


@router.get("/teams/{team_id}/version")
def team_version(
    team_id: uuid.UUID, caller: CurrentPrincipal, service: GameServiceDep
) -> VersionOut:
    """A small value that changes with every change of the team's board."""
    return service.team_version(team_id, caller.id, caller.role)


@router.get("/teams/{team_id}/board")
def get_board(team_id: uuid.UUID, caller: CurrentPrincipal, service: GameServiceDep) -> BoardOut:
    """The board of a team: cards, WIP counters and today's dice."""
    return service.board(team_id, caller.id, caller.role)


@router.get("/sessions/{session_id}/step")
def current_step(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: StepServiceDep
) -> StepOut:
    """The step of the game for the facilitator, with the rule of the step (US-32)."""
    step, opened = service.step(session_id, facilitator.id)
    return StepOut(
        code=step.code,
        day=step.day,
        title=step.title,
        detail=step.detail,
        help=step.help,
        close_allowed=step.close_allowed,
        help_opened=opened,
    )


@router.post("/sessions/{session_id}/help")
def open_help(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: StepServiceDep
) -> HelpOpenedOut:
    """Count an opening of the step help, a measure of the pilot (US-32)."""
    return HelpOpenedOut(help_opened=service.open_help(session_id, facilitator.id))


@router.get("/sessions/{session_id}/rounds")
def rounds(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: GameServiceDep
) -> list[RoundOut]:
    """Metrics of each started round per team: Round 2 of a team starts on its day when the WIP
    limits were first switched on."""
    return service.rounds(session_id, facilitator.id)


XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _download(content: bytes | str, media_type: str, filename: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(content=content, media_type=media_type, headers=headers)


@router.get(
    "/sessions/{session_id}/export.xlsx",
    response_class=Response,
    responses={200: {"content": {XLSX_TYPE: {}}}},
)
def export_xlsx(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: ExportServiceDep
) -> Response:
    """The log in the layout of the supervisor's logging table: a sheet per team (US-18)."""
    filename, content = service.xlsx(session_id, facilitator.id)
    return _download(content, XLSX_TYPE, filename)


@router.get(
    "/sessions/{session_id}/export.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_csv(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: ExportServiceDep
) -> Response:
    """One row per logged movement (US-17 columns), for every team of the session (US-18)."""
    filename, content = service.csv(session_id, facilitator.id)
    # The byte order mark lets Excel read the UTF-8 names (such as Cyrillic ones) correctly.
    return _download("\ufeff" + content, "text/csv; charset=utf-8", filename)


@router.get(
    "/sessions/{session_id}/refused.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_refusals(
    session_id: uuid.UUID, facilitator: CurrentFacilitator, service: ExportServiceDep
) -> Response:
    """One row per action of a player that the rules refused, with the reason (UC-02 4a, K4)."""
    filename, content = service.refusals(session_id, facilitator.id)
    return _download("\ufeff" + content, "text/csv; charset=utf-8", filename)


@router.get("/teams/{team_id}/flow")
def get_flow(
    team_id: uuid.UUID, caller: CurrentPrincipal, service: GameServiceDep
) -> list[CardFlowOut]:
    """Pull day, Done day and Lead Time of every card of a team."""
    return service.flow(team_id, caller.id, caller.role)


@router.post("/teams/{team_id}/dice")
def roll_die(
    team_id: uuid.UUID, body: DiceRequest, player: CurrentParticipant, service: GameServiceDep
) -> DiceOut:
    """Roll the die of a stage; once per stage and day."""
    return service.roll(team_id, player.id, body)


@router.post("/teams/{team_id}/spend")
def spend_points(
    team_id: uuid.UUID, body: SpendRequest, player: CurrentParticipant, service: GameServiceDep
) -> SpendOut:
    """Spend die points on a card; help from another stage counts half, rounded down."""
    return service.spend(team_id, player.id, body)


@router.post("/teams/{team_id}/refactor")
def refactor(team_id: uuid.UUID, player: CurrentParticipant, service: GameServiceDep) -> DiceOut:
    """Spend the whole Development roll of today on refactoring: later rolls +1 (US-14)."""
    return service.refactor(team_id, player.id)


@router.post("/teams/{team_id}/cards/{card_id}/correct")
def correct_card(
    team_id: uuid.UUID,
    card_id: uuid.UUID,
    body: CorrectionRequest,
    facilitator: CurrentFacilitator,
    service: GameServiceDep,
) -> CardOut:
    """The facilitator puts a card into any column with a comment; logged as manual (US-06)."""
    return service.correct_card(team_id, card_id, facilitator.id, body)


@router.post("/sessions/{session_id}/pause")
def pause(
    session_id: uuid.UUID,
    body: PauseRequest,
    facilitator: CurrentFacilitator,
    service: GameServiceDep,
) -> SessionOut:
    """Pause the game, so that moves, rolls and spends are refused, or resume it (US-06)."""
    return SessionOut.model_validate(
        service.set_paused(session_id, facilitator.id, paused=body.paused)
    )


@router.post("/teams/{team_id}/cards/{card_id}/move")
def move_card(
    team_id: uuid.UUID,
    card_id: uuid.UUID,
    body: MoveRequest,
    player: CurrentParticipant,
    service: GameServiceDep,
) -> MoveOut:
    """Move a card to the next stage; a repeated request id changes nothing."""
    return service.move(team_id, card_id, player.id, body)
