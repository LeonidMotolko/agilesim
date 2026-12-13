"""Business logic in the database: append-only logs, triggers, masking, views and roles."""

import uuid
from decimal import Decimal
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from agilesim.db.enums import CardColumnState, EventSource
from agilesim.db.models import CardMovement, DiceRoll, GameEvent, GameSession, Participant, Team
from agilesim.repositories.events import EventRepository
from agilesim.repositories.game import GameRepository
from agilesim.repositories.sessions import SessionRepository
from tests.db import factories as f
from tests.db.conftest import as_role, failing

pytestmark = pytest.mark.db

READY = CardColumnState.READY
IN_PROGRESS = CardColumnState.IN_PROGRESS


# ------------------------------------------------------------------ append-only logs


def test_a_logged_movement_cannot_be_updated(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    movement = f.move(db, card, "analysis", day=1, state=READY)

    with failing(db, IntegrityError, match="append-only"):
        db.execute(sa.update(CardMovement).where(CardMovement.id == movement.id).values(day=2))


def test_a_logged_movement_cannot_be_deleted(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    movement = f.move(db, card, "analysis", day=1, state=READY)

    with failing(db, IntegrityError, match="append-only"):
        db.execute(sa.delete(CardMovement).where(CardMovement.id == movement.id))


def test_a_dice_roll_cannot_be_changed(db: Session) -> None:
    team = f.make_team(db)
    stage = f.stages(db)["development"]
    roll = DiceRoll(team_id=team.id, stage_id=stage.id, day=3, value=5, request_id=uuid.uuid4())
    db.add(roll)
    db.flush()

    with failing(db, IntegrityError, match="append-only"):
        db.execute(sa.update(DiceRoll).where(DiceRoll.id == roll.id).values(value=6))


def test_deleting_a_session_removes_its_logs(db: Session) -> None:
    session = f.make_session(db)
    team = f.make_team(db, session)
    card = f.make_card(db, team, 104, 100)
    f.move(db, card, "analysis", day=1, state=READY)

    db.execute(sa.delete(GameSession).where(GameSession.id == session.id))

    assert db.scalar(sa.select(sa.func.count()).select_from(CardMovement)) == 0


def test_deleting_a_session_removes_its_teams_and_participants(db: Session) -> None:
    session = f.make_session(db)
    team = f.make_team(db, session)
    participant = f.make_participant(db, team)
    card = f.make_card(db, team, 104, 100)
    f.move(db, card, "analysis", day=1, state=READY, actor_participant_id=participant.id)

    db.execute(sa.delete(GameSession).where(GameSession.id == session.id))

    remaining = [
        db.scalar(sa.select(sa.func.count()).select_from(model))
        for model in (Team, Participant, CardMovement)
    ]
    assert remaining == [0, 0, 0]


def test_removing_a_participant_anonymises_the_log(db: Session) -> None:
    team = f.make_team(db)
    participant = f.make_participant(db, team)
    card = f.make_card(db, team, 104, 100)
    movement = f.move(db, card, "analysis", day=1, state=READY, actor_participant_id=participant.id)

    db.execute(sa.delete(Participant).where(Participant.id == participant.id))
    db.refresh(movement)

    assert movement.actor_participant_id is None


# ------------------------------------------------------------------ triggers


def test_a_movement_updates_the_cards_position(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    stages = f.stages(db)
    assert card.stage_id == stages["backlog"].id

    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)

    assert (card.stage_id, card.stage_state) == (stages["analysis"].id, IN_PROGRESS)


def test_a_movement_from_the_wrong_position_is_refused(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    stages = f.stages(db)
    stale = CardMovement(
        team_id=card.team_id,
        card_id=card.id,
        day=1,
        from_stage_id=stages["development"].id,
        to_stage_id=stages["testing"].id,
        request_id=uuid.uuid4(),
    )
    db.add(stale)

    with failing(db, IntegrityError, match="not where the movement says"):
        db.flush()


def test_a_card_can_enter_the_board_without_a_source_stage(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 0, 0)
    stages = f.stages(db)
    db.add(
        CardMovement(
            team_id=card.team_id,
            card_id=card.id,
            day=7,
            from_stage_id=None,
            to_stage_id=stages["analysis"].id,
            to_state=READY,
            request_id=uuid.uuid4(),
        )
    )
    db.flush()
    db.refresh(card)

    assert (card.stage_id, card.stage_state) == (stages["analysis"].id, READY)


def test_a_card_already_on_the_board_cannot_enter_it_again(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)
    f.move(db, card, "done", day=5)

    with failing(db, IntegrityError, match="already on the board"):
        f.move(db, card, "analysis", day=6, state=IN_PROGRESS, from_stage_id=None, from_state=None)


def test_updated_at_is_maintained_by_a_trigger(db: Session) -> None:
    facilitator = f.make_facilitator(db)

    facilitator.display_name = "Renamed"
    db.flush()
    db.refresh(facilitator)

    assert facilitator.updated_at > facilitator.created_at


# ------------------------------------------------------------------ masking


def test_mask_email_keeps_the_first_letter_and_the_domain(db: Session) -> None:
    assert db.scalar(sa.text("SELECT mask_email('anna.k@example.com')")) == "a***@example.com"
    assert db.scalar(sa.text("SELECT mask_email(NULL)")) is None


def test_mask_name_keeps_only_the_first_letter(db: Session) -> None:
    assert db.scalar(sa.text("SELECT mask_name(' Anna Kowalska')")) == "A***"
    assert db.scalar(sa.text("SELECT mask_name(NULL)")) is None


def test_masked_view_hides_the_address_and_the_name(db: Session) -> None:
    f.make_facilitator(db, "anna.k@example.com")

    rows = db.execute(
        sa.text("SELECT display_name_masked, email_masked FROM facilitators_masked")
    ).all()

    assert [tuple(row) for row in rows] == [("K***", "a***@example.com")]


def test_participants_masked_view_hides_the_name(db: Session) -> None:
    f.make_participant(db, f.make_team(db), "Anna")

    names = db.scalars(sa.text("SELECT display_name_masked FROM participants_masked")).all()

    assert names == ["A***"]


# ------------------------------------------------------------------ metrics views


def reference_team(db: Session) -> tuple[GameSession, Team]:
    """Reference cards of the analysis: ID-104 (1->5), 105 (1->3), 115 (1->8), 102 (1->2)."""
    session = f.make_session(db)
    team = f.make_team(db, session)
    for number, value, pulled, done in [
        (104, 100, 1, 5),
        (105, 80, 1, 3),
        (115, 110, 1, 8),
        (102, 40, 1, 2),
    ]:
        f.play_to_done(db, f.make_card(db, team, number, value), pulled=pulled, done=done)
    return session, team


def lead_times(db: Session, team_id: uuid.UUID) -> dict[int, int | None]:
    rows = db.execute(
        sa.text("SELECT card_number, lead_time_days FROM card_flow WHERE team_id = :t"),
        {"t": team_id},
    )
    return {row.card_number: row.lead_time_days for row in rows}


def cycle_times(db: Session, team_id: uuid.UUID) -> dict[int, int | None]:
    rows = db.execute(
        sa.text("SELECT card_number, cycle_time_days FROM card_flow WHERE team_id = :t"),
        {"t": team_id},
    )
    return {row.card_number: row.cycle_time_days for row in rows}


def set_conventions(db: Session, session: GameSession, **values: str) -> None:
    db.execute(sa.update(GameSession).where(GameSession.id == session.id).values(**values))


def test_lead_time_is_done_day_minus_pull_day_by_default(db: Session) -> None:
    # US-19 AC1: without waiting days Cycle Time equals Lead Time.
    _, team = reference_team(db)

    assert lead_times(db, team.id) == {104: 4, 105: 2, 115: 7, 102: 1}
    assert cycle_times(db, team.id) == {104: 4, 105: 2, 115: 7, 102: 1}


def test_lead_time_can_count_the_pull_day_too(db: Session) -> None:
    # US-19 AC2.
    session, team = reference_team(db)

    set_conventions(db, session, lead_time_convention="inclusive")

    assert lead_times(db, team.id) == {104: 5, 105: 3, 115: 8, 102: 2}
    assert cycle_times(db, team.id) == {104: 5, 105: 3, 115: 8, 102: 2}


def waiting_card(db: Session) -> tuple[GameSession, Team]:
    """US-19 AC3: Analysis on day 1 (ready the same day), waiting on days 2 and 3,
    Development on day 4, Test on day 5, Done on day 6."""
    session = f.make_session(db)
    team = f.make_team(db, session)
    card = f.make_card(db, team, 104, 100)
    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)
    f.move(db, card, "analysis", day=1, state=READY)
    f.move(db, card, "development", day=4, state=IN_PROGRESS)
    f.move(db, card, "testing", day=5, state=IN_PROGRESS)
    f.move(db, card, "done", day=6)
    return session, team


def test_cycle_time_leaves_out_the_days_a_card_waited_in_ready(db: Session) -> None:
    session, team = waiting_card(db)

    assert lead_times(db, team.id) == {104: 5}
    assert cycle_times(db, team.id) == {104: 3}

    set_conventions(db, session, lead_time_convention="inclusive")
    assert (lead_times(db, team.id), cycle_times(db, team.id)) == ({104: 6}, {104: 4})

    set_conventions(db, session, cycle_time_definition="elapsed")
    assert cycle_times(db, team.id) == {104: 6}


def test_a_day_with_a_move_out_of_ready_is_not_a_waiting_day(db: Session) -> None:
    session = f.make_session(db)
    team = f.make_team(db, session)
    card = f.make_card(db, team, 105, 80)
    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)
    f.move(db, card, "analysis", day=2, state=READY)  # finished on day 2: a working day
    f.move(db, card, "development", day=3, state=READY)  # moved and finished on day 3
    f.move(db, card, "testing", day=5, state=IN_PROGRESS)  # day 4 waited in ready
    f.move(db, card, "done", day=6)

    assert lead_times(db, team.id) == {105: 5}
    assert cycle_times(db, team.id) == {105: 4}


def test_cards_not_in_done_have_no_cycle_time(db: Session) -> None:
    team = f.make_team(db)
    card = f.make_card(db, team, 106, 90)
    f.move(db, card, "analysis", day=1, state=READY)

    assert cycle_times(db, team.id) == {106: None}


def test_money_counts_only_cards_in_done(db: Session) -> None:
    _, team = reference_team(db)
    unfinished = f.make_card(db, team, 106, 90)
    f.move(db, unfinished, "analysis", day=2, state=IN_PROGRESS)

    row = db.execute(
        sa.text(
            "SELECT done_cards, money_earned, avg_lead_time_days, avg_cycle_time_days "
            "FROM team_results WHERE team_id = :t"
        ),
        {"t": team.id},
    ).one()

    assert row.done_cards == 4
    assert row.money_earned == Decimal(330)
    assert row.avg_lead_time_days == Decimal("3.5")  # (4 + 2 + 7 + 1) / 4
    assert row.avg_cycle_time_days == Decimal("3.5")
    assert lead_times(db, team.id)[106] is None


def test_cards_that_were_never_pulled_have_no_dates(db: Session) -> None:
    team = f.make_team(db)
    f.make_card(db, team, 113, 70)

    row = db.execute(
        sa.text("SELECT pulled_day, done_day, lead_time_days FROM card_flow WHERE team_id = :t"),
        {"t": team.id},
    ).one()

    assert tuple(row) == (None, None, None)


def test_teams_are_ranked_by_money(db: Session) -> None:
    session = f.make_session(db)
    alpha, beta = f.make_team(db, session, "Alpha"), f.make_team(db, session, "Beta")
    f.play_to_done(db, f.make_card(db, alpha, 115, 110), pulled=1, done=8)
    f.play_to_done(db, f.make_card(db, alpha, 104, 100), pulled=1, done=5)
    f.play_to_done(db, f.make_card(db, beta, 104, 100), pulled=1, done=6)

    rows = db.execute(
        sa.text(
            "SELECT team_name, money_earned, money_rank FROM team_results "
            "WHERE session_id = :s ORDER BY money_rank"
        ),
        {"s": session.id},
    ).all()

    assert [(r.team_name, r.money_earned, r.money_rank) for r in rows] == [
        ("Alpha", Decimal(210), 1),
        ("Beta", Decimal(100), 2),
    ]


def flow(db: Session, card_id: uuid.UUID) -> tuple[int | None, int | None, int | None]:
    row = db.execute(
        sa.text("SELECT pulled_day, done_day, lead_time_days FROM card_flow WHERE card_id = :c"),
        {"c": card_id},
    ).one()
    return (row.pulled_day, row.done_day, row.lead_time_days)


def results(db: Session, team_id: uuid.UUID) -> tuple[int, Decimal]:
    row = db.execute(
        sa.text("SELECT done_cards, money_earned FROM team_results WHERE team_id = :t"),
        {"t": team_id},
    ).one()
    return (row.done_cards, row.money_earned)


def correction(db: Session) -> dict[str, Any]:
    """Fields of a manual correction by the facilitator (US-06)."""
    return {
        "is_manual": True,
        "comment": "moved by mistake",
        "actor_facilitator_id": f.make_facilitator(db).id,
    }


def test_a_card_moved_back_out_of_done_earns_nothing_until_it_is_done_again(db: Session) -> None:
    team = f.make_team(db)
    card = f.make_card(db, team, 104, 100)
    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)
    f.move(db, card, "done", day=3)
    f.move(db, card, "testing", day=3, state=IN_PROGRESS, **correction(db))

    assert flow(db, card.id) == (1, None, None)
    assert results(db, team.id) == (0, Decimal(0))

    f.move(db, card, "done", day=6)

    assert flow(db, card.id) == (1, 6, 5)  # Done day 6 minus pull day 1
    assert results(db, team.id) == (1, Decimal(100))


def test_a_card_returned_to_the_backlog_counts_from_its_next_pull(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 105, 80)
    f.move(db, card, "analysis", day=1, state=IN_PROGRESS)
    f.move(db, card, "backlog", day=1, **correction(db))

    assert flow(db, card.id) == (None, None, None)
    assert daily_states(db, card.id) == []

    f.play_to_done(db, card, pulled=2, done=4)

    assert flow(db, card.id) == (2, 4, 2)


def test_a_card_entering_the_board_directly_is_pulled_on_that_day(db: Session) -> None:
    session = f.make_session(db, current_day=8)
    team = f.make_team(db, session)
    team.current_day = 8  # the daily states run to the team's own day (0017)
    card = f.make_card(db, team, 0, 0)
    f.move(db, card, "development", day=7, state=IN_PROGRESS, from_stage_id=None, from_state=None)

    assert flow(db, card.id) == (7, None, None)
    assert daily_states(db, card.id) == [
        (7, "development", "in_progress"),
        (8, "development", "in_progress"),
    ]

    f.move(db, card, "done", day=8)

    assert flow(db, card.id) == (7, 8, 1)


def daily_states(db: Session, card_id: uuid.UUID) -> list[tuple[int, str, str | None]]:
    rows = db.execute(
        sa.text(
            "SELECT day, stage_code, stage_state FROM card_daily_state "
            "WHERE card_id = :c ORDER BY day"
        ),
        {"c": card_id},
    )
    return [(row.day, row.stage_code, row.stage_state) for row in rows]


def test_daily_state_has_no_gap_between_the_pull_and_done(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)
    f.move(db, card, "analysis", day=1, state=READY)
    f.move(db, card, "analysis", day=2, state=IN_PROGRESS)
    f.move(db, card, "development", day=3, state=READY)
    f.move(db, card, "development", day=4, state=IN_PROGRESS)
    f.move(db, card, "done", day=5)

    assert daily_states(db, card.id) == [
        (1, "analysis", "ready"),
        (2, "analysis", "in_progress"),
        (3, "development", "ready"),
        (4, "development", "in_progress"),
        (5, "done", None),
    ]


def test_daily_state_of_an_unfinished_card_runs_to_its_teams_day(db: Session) -> None:
    session = f.make_session(db)
    team = f.make_team(db, session)
    other = f.make_team(db, session, "Beta")
    card = f.make_card(db, team, 106, 90)
    f.move(db, card, "analysis", day=3, state=IN_PROGRESS)
    db.execute(sa.update(GameSession).where(GameSession.id == session.id).values(current_day=7))
    db.execute(sa.update(Team).where(Team.id == team.id).values(current_day=5))
    db.execute(sa.update(Team).where(Team.id == other.id).values(current_day=7))

    assert daily_states(db, card.id) == [
        (3, "analysis", "in_progress"),
        (4, "analysis", "in_progress"),
        (5, "analysis", "in_progress"),
    ]


# ------------------------------------------------------------------ roles and privileges


def test_application_roles_are_not_superusers(db: Session) -> None:
    rows = db.execute(
        sa.text(
            "SELECT rolname, rolsuper, rolcanlogin, rolcreaterole FROM pg_roles "
            "WHERE rolname IN ('app_read', 'app_write', 'app_admin')"
        )
    ).all()

    assert {row.rolname for row in rows} == {"app_read", "app_write", "app_admin"}
    assert not any(row.rolsuper or row.rolcanlogin or row.rolcreaterole for row in rows)
    assert db.scalar(sa.text("SELECT pg_has_role('app_write', 'app_read', 'member')"))


def test_every_table_and_view_is_readable_by_app_read(db: Session) -> None:
    names = db.scalars(
        sa.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
        )
    ).all()

    assert len(names) >= 23  # 18 tables + 5 views
    for name in names:
        # Column-level grants count: facilitators and participants are readable without names.
        granted = db.scalar(
            sa.text("SELECT has_any_column_privilege('app_read', :n, 'SELECT')"),
            {"n": f"public.{name}"},
        )
        assert granted, f"app_read cannot read {name}: add the grant to a migration"


def can_read(db: Session, role: str, table: str, column: str) -> bool:
    return bool(
        db.scalar(
            sa.text("SELECT has_column_privilege(:r, :t, :c, 'SELECT')"),
            {"r": role, "t": table, "c": column},
        )
    )


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("facilitators", "email"),
        ("facilitators", "password_hash"),
        ("facilitators", "display_name"),
        ("participants", "display_name"),
        ("participants", "token_hash"),
    ],
)
def test_app_read_sees_no_personal_columns(db: Session, table: str, column: str) -> None:
    assert not can_read(db, "app_read", table, column)
    assert can_read(db, "app_read", table, "id")
    assert can_read(db, "app_write", table, column)


def test_app_read_reads_participants_without_names(db: Session) -> None:
    f.make_participant(db, f.make_team(db))

    with as_role(db, "app_read"):
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("SELECT display_name FROM participants"))
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("SELECT token_hash FROM participants"))
        roles = db.scalars(sa.text("SELECT role FROM participants")).all()
        masked = db.scalars(sa.text("SELECT display_name_masked FROM participants_masked")).all()

    assert roles == ["player"]
    assert masked == ["A***"]


def test_app_read_cannot_select_the_email_column(db: Session) -> None:
    f.make_facilitator(db)

    with as_role(db, "app_read"):
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("SELECT email FROM facilitators"))
        masked = db.execute(sa.text("SELECT email_masked FROM facilitators_masked")).all()

    assert len(masked) == 1


def test_app_read_cannot_write(db: Session) -> None:
    session = f.make_session(db)

    with as_role(db, "app_read"):
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("UPDATE game_sessions SET name = 'x'"))
        assert db.scalar(sa.text("SELECT name FROM game_sessions")) == session.name


def test_app_write_plays_the_game_but_cannot_rewrite_history(db: Session) -> None:
    card = f.make_card(db, f.make_team(db), 104, 100)

    with as_role(db, "app_write"):
        f.move(db, card, "analysis", day=1, state=READY)
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("UPDATE card_movements SET day = 9"))
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("DELETE FROM card_movements"))


def test_app_write_can_take_the_row_locks_the_game_needs(db: Session) -> None:
    team = f.make_team(db)
    card = f.make_card(db, team, 104, 100)
    analysis = f.stages(db)["analysis"]
    repo = GameRepository(db)
    event = GameEvent(
        session_id=team.session_id,
        day=1,
        title="Fire drill",
        description="Everyone leaves the room.",
        source=EventSource.MANUAL,
    )
    db.add(event)

    with as_role(db, "app_write"):
        assert repo.get_card(team.id, card.id, lock=True) is not None
        repo.lock_team(team.id)
        assert repo.get_roll(team.id, analysis.id, 1) is None
        assert SessionRepository(db).get_for_update(team.session_id) is not None
        assert EventRepository(db).get(team.session_id, event.id) is not None
        # The dice log is append-only, so a row lock on it is refused: never lock rolls.
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.select(DiceRoll).with_for_update())


def test_app_write_cannot_change_the_scenario_catalogue(db: Session) -> None:
    f.startup_flow(db)

    with as_role(db, "app_write"):
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("UPDATE scenario_stages SET default_wip_limit = 9"))
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("DELETE FROM scenarios"))


def test_app_write_can_only_add_a_template_version(db: Session) -> None:
    """US-28 (0016): the API saves an edited template as a new version, it never changes one."""
    with as_role(db, "app_write"):
        db.execute(
            sa.text(
                "INSERT INTO scenarios (code, version, kind, name) "
                "VALUES ('startup-flow', 2, 'kanban', 'Startup Flow 2')"
            )
        )
        with failing(db, DBAPIError, match="permission denied"):
            db.execute(sa.text("UPDATE scenarios SET name = 'x' WHERE version = 2"))


def test_app_admin_can_change_the_scenario_catalogue(db: Session) -> None:
    with as_role(db, "app_admin"):
        db.execute(
            sa.text("UPDATE scenario_stages SET default_wip_limit = 4 WHERE code = 'testing'")
        )
        limit = db.scalar(
            sa.text("SELECT default_wip_limit FROM scenario_stages WHERE code = 'testing'")
        )

    assert limit == 4
