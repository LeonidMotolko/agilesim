"""Closed vocabularies stored as text columns guarded by CHECK constraints."""

from enum import StrEnum


class ScenarioKind(StrEnum):
    KANBAN = "kanban"
    SCRUM = "scrum"


class StageKind(StrEnum):
    BACKLOG = "backlog"
    WORK = "work"
    DONE = "done"


class EventEffect(StrEnum):
    """Mechanical effect of an event; applied by the rule engine, not by the database."""

    NONE = "none"
    PULL_CARDS = "pull_cards"
    BLOCK_TOP_CARD = "block_top_card"
    DEV_ROLL_BONUS = "dev_roll_bonus"
    EMERGENCY_CARD = "emergency_card"
    SKIP_ROLL = "skip_roll"  # the die of a stage is not rolled on the event's day (0015)
    ROLL_MODIFIER = "roll_modifier"  # rolls of a stage give more or fewer points that day (0015)


# Effects of the scenario's event cards (``scenario_events``).
SCENARIO_EFFECTS = (
    EventEffect.NONE,
    EventEffect.PULL_CARDS,
    EventEffect.BLOCK_TOP_CARD,
    EventEffect.DEV_ROLL_BONUS,
    EventEffect.EMERGENCY_CARD,
)
# Effects the facilitator can give an event of her own (``game_events.effect``, 0015).
CUSTOM_EFFECTS = (
    EventEffect.NONE,
    EventEffect.BLOCK_TOP_CARD,
    EventEffect.SKIP_ROLL,
    EventEffect.ROLL_MODIFIER,
    EventEffect.PULL_CARDS,
)


class LeadTimeConvention(StrEnum):
    INCLUSIVE = "inclusive"  # Done day - pull day + 1
    DIFFERENCE = "difference"  # Done day - pull day (default, US-19)


class CycleTimeDefinition(StrEnum):
    ACTIVE = "active"  # Lead Time without the days spent waiting in "ready" (default, Q17)
    ELAPSED = "elapsed"  # equal to Lead Time


class SessionStatus(StrEnum):
    LOBBY = "lobby"
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"


class ParticipantRole(StrEnum):
    PLAYER = "player"
    SCRUM_MASTER = "scrum_master"


class CardColumnState(StrEnum):
    """Sub-state of a card inside a board column."""

    IN_PROGRESS = "in_progress"
    READY = "ready"


class EventSource(StrEnum):
    TEMPLATE = "template"
    AI = "ai"
    MANUAL = "manual"


class EventStatus(StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    APPLIED = "applied"
    DISMISSED = "dismissed"


class SurveyPhase(StrEnum):
    PRE = "pre"
    POST = "post"


class RefusedAction(StrEnum):
    """What a player tried when the rules refused it (0021)."""

    ROLL = "roll"
    SPEND = "spend"
    MOVE = "move"
    REFACTOR = "refactor"
    CLOSE_DAY = "close_day"


class AiDraftKind(StrEnum):
    EVENT = "event"
    RETRO_FEEDBACK = "retro_feedback"


class AiDraftStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class SprintPhase(StrEnum):
    """Phases of a LegoScrum sprint (US-26, UC-03)."""

    PLANNING = "planning"
    SPRINTING = "sprinting"
    REVIEW = "review"
    RETROSPECTIVE = "retrospective"


class SprintItemStatus(StrEnum):
    PLANNED = "planned"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
