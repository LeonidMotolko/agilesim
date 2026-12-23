"""ORM models of the AgileSim schema (PostgreSQL, third normal form).

Layout of the schema:

* scenario catalogue (reference data, managed by administrators):
  ``scenarios``, ``scenario_stages``, ``scenario_cards``, ``scenario_card_work``,
  ``scenario_events``;
* accounts and game sessions: ``facilitators``, ``game_sessions``, ``session_stage_limits``,
  ``teams``, ``participants``;
* game state: ``cards``, ``card_work``, ``game_events``, ``game_event_teams``,
  ``survey_responses``, ``ai_drafts``;
* append-only logs: ``card_movements``, ``dice_rolls``, ``point_spends``.

Functions, triggers, views and role grants live in the migrations (they are not mapped).
The data dictionary is in ``docs/database.md``.
"""

import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from agilesim.db.base import (
    Base,
    bigint_pk,
    created_at,
    enum_check,
    enum_type,
    members_check,
    uuid_pk,
)
from agilesim.db.enums import (
    CUSTOM_EFFECTS,
    SCENARIO_EFFECTS,
    AiDraftKind,
    AiDraftStatus,
    CardColumnState,
    CycleTimeDefinition,
    EventEffect,
    EventSource,
    EventStatus,
    LeadTimeConvention,
    ParticipantRole,
    RefusedAction,
    ScenarioKind,
    SessionStatus,
    SprintItemStatus,
    SprintPhase,
    StageKind,
    SurveyPhase,
)

# Password hashes must be Argon2 (PHC string) or bcrypt output; plain text, MD5 and SHA-1 are
# rejected by the database (migration 0005).
HASH_FORMAT_REGEX = (
    r"^(\$argon2(id|i|d)\$v=[0-9]+\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+"
    r"|\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53})$"
)


def _updated_at() -> Mapped[datetime]:
    return mapped_column(server_default=sa.func.now())


# --------------------------------------------------------------------------- scenario catalogue


class Scenario(Base):
    """A template version, or the private card list of one Startup Flow session (0017)."""

    __tablename__ = "scenarios"
    __table_args__ = (
        # Only the shared template versions are numbered; a session's private copy keeps the
        # code and version it was copied from (0017).
        sa.Index(
            "uq_scenarios_code_version",
            "code",
            "version",
            unique=True,
            postgresql_where=sa.text("owner_session_id IS NULL"),
        ),
        sa.Index("uq_scenarios_owner_session_id", "owner_session_id", unique=True),
        enum_check("kind", ScenarioKind),
        sa.CheckConstraint("version >= 1", name="version_positive"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(sa.String(40))
    version: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="1")
    kind: Mapped[ScenarioKind] = mapped_column(enum_type(ScenarioKind))
    name: Mapped[str] = mapped_column(sa.String(120))
    created_at: Mapped[datetime] = created_at()
    # The session whose private card list this is (0017); NULL: a shared template version.
    owner_session_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE", use_alter=True)
    )


class ScenarioStage(Base):
    """A board column of a scenario (Backlog, Analysis, Development, Testing, Done)."""

    __tablename__ = "scenario_stages"
    __table_args__ = (
        sa.UniqueConstraint("scenario_id", "code", name="uq_scenario_stages_code"),
        sa.UniqueConstraint("scenario_id", "position", name="uq_scenario_stages_position"),
        sa.UniqueConstraint("id", "scenario_id", name="uq_scenario_stages_id_scenario"),
        enum_check("kind", StageKind),
        sa.CheckConstraint("position >= 0", name="position_non_negative"),
        sa.CheckConstraint(
            "default_wip_limit IS NULL OR default_wip_limit >= 1", name="wip_limit_positive"
        ),
        sa.CheckConstraint(
            "kind = 'work' OR default_wip_limit IS NULL", name="wip_limit_only_for_work"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenarios.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(sa.String(32))
    name: Mapped[str] = mapped_column(sa.String(60))
    kind: Mapped[StageKind] = mapped_column(enum_type(StageKind))
    position: Mapped[int] = mapped_column(sa.SmallInteger())
    default_wip_limit: Mapped[int | None] = mapped_column(sa.SmallInteger())


class ScenarioCard(Base):
    """A ticket of the scenario backlog: id, business value in dollars."""

    __tablename__ = "scenario_cards"
    __table_args__ = (
        sa.UniqueConstraint("scenario_id", "number", name="uq_scenario_cards_number"),
        sa.UniqueConstraint("id", "scenario_id", name="uq_scenario_cards_id_scenario"),
        sa.CheckConstraint("number >= 0", name="number_non_negative"),
        sa.CheckConstraint("value >= 0", name="value_non_negative"),
        sa.CheckConstraint("start_state IN ('in_progress', 'ready')", name="start_state_valid"),
        sa.CheckConstraint(
            "(start_stage_code IS NULL) = (start_state IS NULL)", name="start_position_complete"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenarios.id", ondelete="CASCADE")
    )
    number: Mapped[int] = mapped_column(sa.SmallInteger())
    title: Mapped[str] = mapped_column(sa.String(200))
    value: Mapped[Decimal] = mapped_column(sa.Numeric(10, 2))
    is_emergency: Mapped[bool] = mapped_column(server_default=sa.false())
    # The column the card starts the game in (Q20: the supervisor's start board; 0013); NULL:
    # the card waits in the backlog.
    start_stage_code: Mapped[str | None] = mapped_column(sa.String(32))
    start_state: Mapped[str | None] = mapped_column(sa.String(11))
    # The facilitator wrote the card while the game ran (0017); it is on the chosen boards only.
    added_during_game: Mapped[bool] = mapped_column(server_default=sa.false())


class ScenarioCardWork(Base):
    """Work squares a scenario card needs on one stage (a card has one row per work stage)."""

    __tablename__ = "scenario_card_work"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["scenario_card_id", "scenario_id"],
            ["scenario_cards.id", "scenario_cards.scenario_id"],
            name="fk_scenario_card_work_card",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["stage_id", "scenario_id"],
            ["scenario_stages.id", "scenario_stages.scenario_id"],
            name="fk_scenario_card_work_stage",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("squares >= 1", name="squares_positive"),
    )

    scenario_card_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    stage_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # Repeats the scenario only so that both composite foreign keys can guarantee that the card
    # and the stage belong to the same scenario without a trigger.
    scenario_id: Mapped[uuid.UUID] = mapped_column()
    squares: Mapped[int] = mapped_column(sa.SmallInteger())


class ScenarioEvent(Base):
    """An event card of the scenario: the library the facilitator triggers events from (0017).

    ``day`` is the day the scenario suggests; no event is scheduled by it any more."""

    __tablename__ = "scenario_events"
    __table_args__ = (
        sa.UniqueConstraint("scenario_id", "code", name="uq_scenario_events_code"),
        sa.UniqueConstraint("id", "scenario_id", name="uq_scenario_events_id_scenario"),
        # The effects of the catalogue; skip_roll and roll_modifier exist only for the
        # facilitator's own events (0015).
        members_check("effect", SCENARIO_EFFECTS),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.CheckConstraint("effect_amount IS NULL OR effect_amount >= 0", name="amount_valid"),
        sa.Index("ix_scenario_events_scenario_id_day", "scenario_id", "day"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenarios.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(sa.String(40))
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    title: Mapped[str] = mapped_column(sa.String(120))
    description: Mapped[str] = mapped_column(sa.Text())
    effect: Mapped[EventEffect] = mapped_column(enum_type(EventEffect))
    effect_amount: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # Cards a pull_cards event pulls, in order (0008); without them the most valuable ones.
    effect_card_numbers: Mapped[list[int] | None] = mapped_column(sa.ARRAY(sa.SmallInteger()))


# --------------------------------------------------------------------------- accounts, sessions


class Facilitator(Base):
    __tablename__ = "facilitators"
    __table_args__ = (
        sa.UniqueConstraint("email", name="uq_facilitators_email"),
        sa.CheckConstraint("email = lower(email)", name="email_lowercase"),
        sa.CheckConstraint("position('@' IN email) > 1", name="email_has_at"),
        sa.CheckConstraint(f"password_hash ~ '{HASH_FORMAT_REGEX}'", name="password_hashed"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(sa.String(254))
    display_name: Mapped[str] = mapped_column(sa.String(80))
    password_hash: Mapped[str] = mapped_column(sa.String(255))
    is_active: Mapped[bool] = mapped_column(server_default=sa.true())
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = _updated_at()


class GameSession(Base):
    __tablename__ = "game_sessions"
    __table_args__ = (
        sa.UniqueConstraint("join_code", name="uq_game_sessions_join_code"),
        enum_check("status", SessionStatus),
        enum_check("lead_time_convention", LeadTimeConvention),
        enum_check("cycle_time_definition", CycleTimeDefinition),
        sa.CheckConstraint("join_code ~ '^[A-Z0-9]{6}$'", name="join_code_format"),
        sa.CheckConstraint("current_day >= 0", name="current_day_non_negative"),
        sa.CheckConstraint("help_opened >= 0", name="help_opened_non_negative"),
        sa.CheckConstraint("emergency_penalty >= 0", name="emergency_penalty_non_negative"),
        sa.CheckConstraint("wip_switched_on_day >= 1", name="wip_switched_on_day_positive"),
        sa.CheckConstraint("sprint_count BETWEEN 1 AND 5", name="sprint_count_range"),
        sa.CheckConstraint("total_days BETWEEN 1 AND 30", name="total_days_range"),
        sa.CheckConstraint("timer_minutes BETWEEN 1 AND 240", name="timer_minutes_range"),
        sa.CheckConstraint("retro_after_day BETWEEN 1 AND 30", name="retro_after_day_range"),
        sa.CheckConstraint("retro_minutes BETWEEN 1 AND 120", name="retro_minutes_range"),
        sa.CheckConstraint("current_sprint >= 1", name="current_sprint_positive"),
        enum_check("sprint_phase", SprintPhase),
        sa.CheckConstraint(
            "finished_at IS NULL OR started_at IS NOT NULL", name="finished_after_started"
        ),
        sa.Index("ix_game_sessions_facilitator_id", "facilitator_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    facilitator_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("facilitators.id", ondelete="RESTRICT")
    )
    scenario_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenarios.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(sa.String(120))
    join_code: Mapped[str] = mapped_column(sa.String(6))
    status: Mapped[SessionStatus] = mapped_column(
        enum_type(SessionStatus), server_default=SessionStatus.LOBBY.value
    )
    # The highest day any team has reached (each team has its own day since 0017).
    current_day: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="0")
    wip_limits_enabled: Mapped[bool] = mapped_column(server_default=sa.false())
    lead_time_convention: Mapped[LeadTimeConvention] = mapped_column(
        enum_type(LeadTimeConvention), server_default=LeadTimeConvention.DIFFERENCE.value
    )
    cycle_time_definition: Mapped[CycleTimeDefinition] = mapped_column(
        enum_type(CycleTimeDefinition), server_default=CycleTimeDefinition.ACTIVE.value
    )
    # How often the facilitator opened the help of a game step (US-32, pilot measure; 0009).
    help_opened: Mapped[int] = mapped_column(sa.Integer(), server_default="0")
    # When the advisory game timer runs out (Q14; 0010, a timer of the whole game since 0018);
    # NULL when no timer runs (also in the lobby: a timer set there starts with the game).
    timer_ends_at: Mapped[datetime | None] = mapped_column()
    # When the facilitator paused the game (US-06; 0011); NULL while it runs.
    paused_at: Mapped[datetime | None] = mapped_column()
    # Settings of the session (0013): money lost when the emergency card is open after the last
    # day (US-13), the +1 of refactoring capped at 6 (US-14), the facilitator's own text sent to
    # the AI (US-23).
    emergency_penalty: Mapped[Decimal] = mapped_column(sa.Numeric(10, 2), server_default="0")
    dev_bonus_capped: Mapped[bool] = mapped_column(server_default=sa.false())
    ai_free_text: Mapped[bool] = mapped_column(server_default=sa.false())
    # The day the WIP limits were switched on (US-15; 0013); NULL while they are off.
    wip_switched_on_day: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # Taken from state_version_seq by a trigger on every change (0013): clients poll it.
    state_version: Mapped[int] = mapped_column(sa.BigInteger(), server_default="0")
    # LegoScrum (0014): number of sprints, the sprint and phase now, link to the whiteboards.
    sprint_count: Mapped[int | None] = mapped_column(sa.SmallInteger())
    current_sprint: Mapped[int | None] = mapped_column(sa.SmallInteger())
    sprint_phase: Mapped[SprintPhase | None] = mapped_column(enum_type(SprintPhase))
    board_url: Mapped[str | None] = mapped_column(sa.String(500))
    # Number of days of a Startup Flow game, chosen at creation (0017).
    total_days: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="8")
    # The length of the game timer the facilitator set, in minutes (0018); NULL: none set.
    timer_minutes: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # The day after which a team's retrospective starts by itself (0020); NULL: only by hand.
    retro_after_day: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # The length of a retrospective when the facilitator gives none, in minutes (0020).
    retro_minutes: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="15")

    @property
    def paused(self) -> bool:
        return self.paused_at is not None

    @property
    def kind(self) -> str:
        """``scrum`` for a LegoScrum session (it has sprints), else ``kanban``."""
        return "scrum" if self.sprint_count is not None else "kanban"

    @property
    def timer_seconds_left(self) -> int | None:
        """Seconds until the game timer runs out (0 once it has), None when no timer runs.

        Sent as a number instead of a time, so a wrong clock on a player's device does not
        change the countdown. While the game is paused the countdown stands still."""
        if self.timer_ends_at is None:
            return None
        now = self.paused_at or datetime.now(UTC)
        left = (self.timer_ends_at - now).total_seconds()
        return max(0, math.ceil(left))

    started_at: Mapped[datetime | None] = mapped_column()
    finished_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = _updated_at()


class SessionStageLimit(Base):
    """WIP limit chosen for one stage of one session (overrides the scenario default)."""

    __tablename__ = "session_stage_limits"
    __table_args__ = (sa.CheckConstraint("wip_limit >= 1", name="wip_limit_positive"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT"), primary_key=True
    )
    wip_limit: Mapped[int] = mapped_column(sa.SmallInteger())


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        sa.UniqueConstraint("session_id", "name", name="uq_teams_session_name"),
        sa.UniqueConstraint("id", "session_id", name="uq_teams_id_session"),
        sa.CheckConstraint("refactored_on_day >= 1", name="refactored_on_day_positive"),
        sa.CheckConstraint("current_day >= 0", name="current_day_non_negative"),
        sa.CheckConstraint("wip_from_day >= 1", name="wip_from_day_positive"),
        sa.Index("ix_teams_captain_id", "captain_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(sa.String(60))
    created_at: Mapped[datetime] = created_at()
    # The day the team spent its whole Development roll on refactoring (US-14; 0012).
    refactored_on_day: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # Taken from state_version_seq by triggers when the team's board changes (0013).
    state_version: Mapped[int] = mapped_column(sa.BigInteger(), server_default="0")
    # LegoScrum: items the team commits to per sprint (US-29; 0014).
    capacity: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # LegoScrum: the team's own whiteboard; the session's board_url is the shared fallback (0015).
    board_url: Mapped[str | None] = mapped_column(sa.String(500))
    # Startup Flow (0017): every team plays at its own pace. The team's own day, the moment it
    # closed its last day, its captain (chosen by the team's vote or set by the facilitator) and
    # its day when the WIP limits were first switched on (Round 2 of the team starts there).
    current_day: Mapped[int] = mapped_column(sa.SmallInteger(), server_default="0")
    finished_at: Mapped[datetime | None] = mapped_column()
    captain_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL", use_alter=True)
    )
    captain_by_facilitator: Mapped[bool] = mapped_column(server_default=sa.false())
    wip_from_day: Mapped[int | None] = mapped_column(sa.SmallInteger())


class TeamRetrospective(Base):
    """A retrospective of one team (US-22; 0020): the team waits until ``ended_at`` is set.

    Its numbers are not stored: they are computed from the logs for first_day..after_day."""

    __tablename__ = "team_retrospectives"
    __table_args__ = (
        sa.UniqueConstraint("team_id", "number", name="uq_team_retrospectives_team_number"),
        sa.CheckConstraint("number >= 1", name="number_positive"),
        sa.CheckConstraint("first_day >= 1 AND after_day >= first_day", name="days_ordered"),
        sa.CheckConstraint("minutes BETWEEN 1 AND 120", name="minutes_range"),
        sa.CheckConstraint("ended_at >= started_at", name="ended_after_started"),
        sa.Index(
            "uq_team_retrospectives_open",
            "team_id",
            unique=True,
            postgresql_where=sa.text("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(sa.SmallInteger())
    first_day: Mapped[int] = mapped_column(sa.SmallInteger())
    after_day: Mapped[int] = mapped_column(sa.SmallInteger())
    minutes: Mapped[int] = mapped_column(sa.SmallInteger())
    # It started by itself after ``game_sessions.retro_after_day``; False: by the facilitator.
    automatic: Mapped[bool] = mapped_column()
    started_at: Mapped[datetime] = created_at()
    ended_at: Mapped[datetime | None] = mapped_column()

    @property
    def seconds_left(self) -> int | None:
        """Seconds until its advisory timer runs out (0 once it has), None after its end."""
        if self.ended_at is not None:
            return None
        passed = (datetime.now(UTC) - self.started_at).total_seconds()
        return max(0, math.ceil(self.minutes * 60 - passed))


class Participant(Base):
    """A player. No account: a display name, a hashed join token and the consent timestamp."""

    __tablename__ = "participants"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["team_id", "session_id"],
            ["teams.id", "teams.session_id"],
            name="fk_participants_team_id_teams",
        ),
        sa.UniqueConstraint("session_id", "display_name", name="uq_participants_session_name"),
        sa.UniqueConstraint("token_hash", name="uq_participants_token_hash"),
        enum_check("role", ParticipantRole),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="token_hash_sha256"),
        sa.CheckConstraint("length(trim(display_name)) >= 1", name="display_name_not_blank"),
        sa.Index("ix_participants_team_id", "team_id"),
        sa.Index("ix_participants_captain_vote_id", "captain_vote_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE")
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column()
    display_name: Mapped[str] = mapped_column(sa.String(60))
    role: Mapped[ParticipantRole] = mapped_column(
        enum_type(ParticipantRole), server_default=ParticipantRole.PLAYER.value
    )
    token_hash: Mapped[str] = mapped_column(sa.String(64))
    consent_given_at: Mapped[datetime] = mapped_column()
    joined_at: Mapped[datetime] = created_at()
    # The member of the same team this player votes for as captain (0017).
    captain_vote_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL")
    )


# --------------------------------------------------------------------------- game state


class Card(Base):
    """A team's copy of a scenario card and its *current* position on the board.

    Title, value and work requirements are not repeated here: they are read from the scenario
    card (third normal form). The position is kept in sync with ``card_movements`` by a trigger.
    """

    __tablename__ = "cards"
    __table_args__ = (
        sa.UniqueConstraint("team_id", "scenario_card_id", name="uq_cards_team_scenario_card"),
        sa.UniqueConstraint("id", "team_id", name="uq_cards_id_team"),
        enum_check("stage_state", CardColumnState),
        sa.CheckConstraint("unblock_points BETWEEN 1 AND 6", name="unblock_points_range"),
        sa.Index("ix_cards_team_id_stage_id", "team_id", "stage_id"),
        sa.Index("ix_cards_scenario_card_id", "scenario_card_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    scenario_card_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_cards.id", ondelete="RESTRICT")
    )
    stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    stage_state: Mapped[CardColumnState | None] = mapped_column(enum_type(CardColumnState))
    is_blocked: Mapped[bool] = mapped_column(server_default=sa.false())
    updated_at: Mapped[datetime] = _updated_at()
    # Points of the card's own stage that remove its block; NULL: 3, the scenario's rule (0015).
    unblock_points: Mapped[int | None] = mapped_column(sa.SmallInteger())


class CardWork(Base):
    """Work squares still open for a card on one stage."""

    __tablename__ = "card_work"
    __table_args__ = (sa.CheckConstraint("squares_left >= 0", name="squares_left_non_negative"),)

    card_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("cards.id", ondelete="CASCADE"), primary_key=True
    )
    stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT"), primary_key=True
    )
    squares_left: Mapped[int] = mapped_column(sa.SmallInteger())


class GameEvent(Base):
    """An event of a session: from the scenario's library, drafted by the AI, or entered by hand.

    ``day`` is the session's day when the event was created; the day of each team it hit is in
    ``game_event_teams``."""

    __tablename__ = "game_events"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["scenario_event_id"],
            ["scenario_events.id"],
            name="fk_game_events_scenario_event_id_scenario_events",
            ondelete="RESTRICT",
        ),
        # A library event can be triggered again (0017); the key lets game_event_teams refer to
        # an event of the same session as its team.
        sa.UniqueConstraint("id", "session_id", name="uq_game_events_id_session"),
        enum_check("source", EventSource),
        enum_check("status", EventStatus),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.CheckConstraint(
            "status NOT IN ('confirmed', 'applied') OR confirmed_at IS NOT NULL",
            name="confirmed_has_timestamp",
        ),
        sa.CheckConstraint(
            "status <> 'applied' OR applied_at IS NOT NULL", name="applied_has_timestamp"
        ),
        sa.CheckConstraint(
            "source <> 'template' OR scenario_event_id IS NOT NULL",
            name="template_event_has_origin",
        ),
        # The facilitator's own events carry their effect (0015); a scenario event takes it
        # from the catalogue.
        members_check("effect", CUSTOM_EFFECTS),
        sa.CheckConstraint(
            "effect_stage IN ('analysis', 'development', 'testing')", name="effect_stage_valid"
        ),
        sa.CheckConstraint("effect_amount BETWEEN 1 AND 5", name="effect_amount_range"),
        sa.CheckConstraint("effect_points BETWEEN -6 AND 6", name="effect_points_range"),
        sa.CheckConstraint(
            "effect IS NULL OR effect NOT IN ('skip_roll', 'roll_modifier') "
            "OR effect_stage IS NOT NULL",
            name="effect_stage_given",
        ),
        sa.CheckConstraint("source <> 'template' OR effect IS NULL", name="template_has_no_effect"),
        sa.CheckConstraint("planned_day BETWEEN 1 AND 30", name="planned_day_range"),
        sa.CheckConstraint("planned OR planned_day IS NULL", name="planned_day_of_planned"),
        sa.Index("ix_game_events_session_id_day", "session_id", "day"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE")
    )
    scenario_event_id: Mapped[uuid.UUID | None] = mapped_column()
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    title: Mapped[str] = mapped_column(sa.String(120))
    description: Mapped[str] = mapped_column(sa.Text())
    source: Mapped[EventSource] = mapped_column(enum_type(EventSource))
    status: Mapped[EventStatus] = mapped_column(
        enum_type(EventStatus), server_default=EventStatus.PROPOSED.value
    )
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("facilitators.id", ondelete="SET NULL")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column()
    applied_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = created_at()
    # The effect of an event of the facilitator's own and its parameters (0015,
    # agilesim.rules.events): stage code, number of cards, points (unblock or roll change).
    effect: Mapped[EventEffect | None] = mapped_column(enum_type(EventEffect))
    effect_stage: Mapped[str | None] = mapped_column(sa.String(32))
    effect_amount: Mapped[int | None] = mapped_column(sa.SmallInteger())
    effect_points: Mapped[int | None] = mapped_column(sa.SmallInteger())
    # An event created for later (0022): it hits each of its teams when the team's ``planned_day``
    # begins (NULL: not decided yet). ``for_all_teams``: every team, also one added afterwards;
    # otherwise the teams named in game_event_teams.
    planned: Mapped[bool] = mapped_column(server_default=sa.false())
    planned_day: Mapped[int | None] = mapped_column(sa.SmallInteger())
    for_all_teams: Mapped[bool] = mapped_column(server_default=sa.false())


class GameEventTeam(Base):
    """A team an event hits, and the team's day when it hit (0017).

    A proposed or planned event names its teams with ``day`` NULL; applying it sets the day of
    each team. ``skipped_reason`` says why a planned event could not happen to the team on its
    day (0022). Rows are only added; only ``day`` or ``skipped_reason`` changes (once)."""

    __tablename__ = "game_event_teams"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["event_id", "session_id"],
            ["game_events.id", "game_events.session_id"],
            name="fk_game_event_teams_event",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["team_id", "session_id"],
            ["teams.id", "teams.session_id"],
            name="fk_game_event_teams_team",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.CheckConstraint("day IS NULL OR skipped_reason IS NULL", name="hit_or_skipped"),
        sa.Index("ix_game_event_teams_team_id_day", "team_id", "day"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    team_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # Repeats the session so that both composite foreign keys keep the event and the team in
    # the same session without a trigger.
    session_id: Mapped[uuid.UUID] = mapped_column()
    day: Mapped[int | None] = mapped_column(sa.SmallInteger())
    skipped_reason: Mapped[str | None] = mapped_column(sa.String(200))


class SurveyResponse(Base):
    """Confidence survey (1-5) answered before and after the game."""

    __tablename__ = "survey_responses"
    __table_args__ = (
        sa.UniqueConstraint("participant_id", "phase", name="uq_survey_responses_phase"),
        enum_check("phase", SurveyPhase),
        sa.CheckConstraint("confidence BETWEEN 1 AND 5", name="confidence_range"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    participant_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="CASCADE")
    )
    phase: Mapped[SurveyPhase] = mapped_column(enum_type(SurveyPhase))
    confidence: Mapped[int] = mapped_column(sa.SmallInteger())
    submitted_at: Mapped[datetime] = created_at()


class AiDraft(Base):
    """Text drafted by the AI assistant; nothing is shown to players before it is approved."""

    __tablename__ = "ai_drafts"
    __table_args__ = (
        enum_check("kind", AiDraftKind),
        enum_check("status", AiDraftStatus),
        sa.CheckConstraint(
            "status = 'draft' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed_has_reviewer",
        ),
        sa.CheckConstraint("team_day BETWEEN 0 AND 30", name="team_day_range"),
        sa.Index("ix_ai_drafts_session_id_kind", "session_id", "kind"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE")
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("teams.id", ondelete="SET NULL")
    )
    kind: Mapped[AiDraftKind] = mapped_column(enum_type(AiDraftKind))
    prompt: Mapped[str] = mapped_column(sa.Text())
    content: Mapped[str] = mapped_column(sa.Text())
    model: Mapped[str] = mapped_column(sa.String(64))
    status: Mapped[AiDraftStatus] = mapped_column(
        enum_type(AiDraftStatus), server_default=AiDraftStatus.DRAFT.value
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("facilitators.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = created_at()
    # The team's day when the draft was made (0018): the players read "Feedback 2 · day 8".
    team_day: Mapped[int | None] = mapped_column(sa.SmallInteger())


# --------------------------------------------------------------------------- append-only logs


class CardMovement(Base):
    """One row per card move. The authoritative history; metrics are computed from it."""

    __tablename__ = "card_movements"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["card_id", "team_id"],
            ["cards.id", "cards.team_id"],
            name="fk_card_movements_card_id_cards",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("team_id", "request_id", name="uq_card_movements_request"),
        enum_check("from_state", CardColumnState),
        enum_check("to_state", CardColumnState),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.CheckConstraint(
            "num_nonnulls(actor_participant_id, actor_facilitator_id) <= 1",
            name="single_actor",
        ),
        sa.CheckConstraint(
            "NOT is_manual OR (comment IS NOT NULL AND actor_facilitator_id IS NOT NULL)",
            name="manual_needs_comment_and_facilitator",
        ),
        sa.Index("ix_card_movements_card_id_day", "card_id", "day"),
        sa.Index("ix_card_movements_team_id_day", "team_id", "day"),
        sa.Index("ix_card_movements_actor_participant_id", "actor_participant_id"),
    )

    id: Mapped[int] = bigint_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    card_id: Mapped[uuid.UUID] = mapped_column()
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    from_stage_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    from_state: Mapped[CardColumnState | None] = mapped_column(enum_type(CardColumnState))
    to_stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    to_state: Mapped[CardColumnState | None] = mapped_column(enum_type(CardColumnState))
    actor_participant_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL")
    )
    actor_facilitator_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("facilitators.id", ondelete="SET NULL")
    )
    request_id: Mapped[uuid.UUID] = mapped_column()
    is_manual: Mapped[bool] = mapped_column(server_default=sa.false())
    comment: Mapped[str | None] = mapped_column(sa.Text())
    occurred_at: Mapped[datetime] = created_at()


class DiceRoll(Base):
    """A die roll: once per team, stage and day (enforced by a unique constraint)."""

    __tablename__ = "dice_rolls"
    __table_args__ = (
        sa.UniqueConstraint("team_id", "stage_id", "day", name="uq_dice_rolls_team_stage_day"),
        sa.UniqueConstraint("team_id", "request_id", name="uq_dice_rolls_request"),
        sa.CheckConstraint("value BETWEEN 1 AND 6", name="value_range"),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.Index("ix_dice_rolls_rolled_by", "rolled_by"),
    )

    id: Mapped[int] = bigint_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    value: Mapped[int] = mapped_column(sa.SmallInteger())
    rolled_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL")
    )
    request_id: Mapped[uuid.UUID] = mapped_column()
    occurred_at: Mapped[datetime] = created_at()


class PointSpend(Base):
    """Dice points spent on a card. Help from another stage counts half, rounded down."""

    __tablename__ = "point_spends"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["card_id", "team_id"],
            ["cards.id", "cards.team_id"],
            name="fk_point_spends_card_id_cards",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("team_id", "request_id", name="uq_point_spends_request"),
        sa.CheckConstraint("day >= 1", name="day_positive"),
        sa.CheckConstraint("points_spent >= 1", name="points_positive"),
        sa.CheckConstraint(
            "squares_crossed = CASE WHEN source_stage_id = target_stage_id "
            "THEN points_spent ELSE points_spent / 2 END",
            name="half_value_rule",
        ),
        sa.Index("ix_point_spends_card_id", "card_id"),
        sa.Index("ix_point_spends_team_id_day", "team_id", "day"),
        sa.Index("ix_point_spends_actor_participant_id", "actor_participant_id"),
    )

    id: Mapped[int] = bigint_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    card_id: Mapped[uuid.UUID] = mapped_column()
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    source_stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    target_stage_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("scenario_stages.id", ondelete="RESTRICT")
    )
    points_spent: Mapped[int] = mapped_column(sa.SmallInteger())
    squares_crossed: Mapped[int] = mapped_column(sa.SmallInteger())
    actor_participant_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL")
    )
    request_id: Mapped[uuid.UUID] = mapped_column()
    occurred_at: Mapped[datetime] = created_at()


class BacklogItem(Base):
    """An item of a LegoScrum product backlog, written by the Product Owner (US-29)."""

    __tablename__ = "backlog_items"
    __table_args__ = (
        sa.CheckConstraint("story_points BETWEEN 1 AND 12", name="story_points_range"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("game_sessions.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(sa.String(200))
    story_points: Mapped[int] = mapped_column(sa.SmallInteger())
    priority: Mapped[int] = mapped_column()
    created_at: Mapped[datetime] = created_at()


class SprintItem(Base):
    """A backlog item a team planned for a sprint, with the review result (US-29, US-30)."""

    __tablename__ = "sprint_items"
    __table_args__ = (
        sa.UniqueConstraint("item_id", "sprint", name="uq_sprint_items_item_sprint"),
        sa.CheckConstraint("sprint >= 1", name="sprint_positive"),
        enum_check("status", SprintItemStatus),
        sa.CheckConstraint("(status = 'planned') = (reviewed_at IS NULL)", name="review_complete"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("teams.id", ondelete="CASCADE"), index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("backlog_items.id", ondelete="CASCADE")
    )
    sprint: Mapped[int] = mapped_column(sa.SmallInteger())
    status: Mapped[SprintItemStatus] = mapped_column(
        enum_type(SprintItemStatus), server_default=SprintItemStatus.PLANNED.value
    )
    note: Mapped[str | None] = mapped_column(sa.Text())
    reviewed_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = created_at()


class RefusedActionLog(Base):
    """An action of a player the rules refused, with the reason they read (UC-02 4a; 0021)."""

    __tablename__ = "refused_actions"
    __table_args__ = (
        sa.CheckConstraint("day >= 0", name="day_non_negative"),
        enum_check("action", RefusedAction),
        sa.Index("ix_refused_actions_team_id", "team_id"),
        sa.Index("ix_refused_actions_participant_id", "participant_id"),
        sa.Index("ix_refused_actions_card_id", "card_id"),
    )

    id: Mapped[int] = bigint_pk()
    team_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("teams.id", ondelete="CASCADE"))
    participant_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("participants.id", ondelete="SET NULL")
    )
    card_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("cards.id", ondelete="CASCADE"))
    day: Mapped[int] = mapped_column(sa.SmallInteger())
    action: Mapped[RefusedAction] = mapped_column(enum_type(RefusedAction))
    # The stage of the die, or the column the card was dropped on.
    target: Mapped[str | None] = mapped_column(sa.String(32))
    code: Mapped[str] = mapped_column(sa.String(32))
    reason: Mapped[str] = mapped_column(sa.String(500))
    occurred_at: Mapped[datetime] = created_at()
