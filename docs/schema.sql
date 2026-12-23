BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001

CREATE TABLE scenarios (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    code VARCHAR(40) NOT NULL, 
    version SMALLINT DEFAULT '1' NOT NULL, 
    kind VARCHAR(6) NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_scenarios PRIMARY KEY (id), 
    CONSTRAINT uq_scenarios_code_version UNIQUE (code, version), 
    CONSTRAINT ck_scenarios_kind_valid CHECK (kind IN ('kanban', 'scrum')), 
    CONSTRAINT ck_scenarios_version_positive CHECK (version >= 1)
);

CREATE TABLE scenario_stages (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    scenario_id UUID NOT NULL, 
    code VARCHAR(32) NOT NULL, 
    name VARCHAR(60) NOT NULL, 
    kind VARCHAR(7) NOT NULL, 
    position SMALLINT NOT NULL, 
    default_wip_limit SMALLINT, 
    CONSTRAINT pk_scenario_stages PRIMARY KEY (id), 
    CONSTRAINT fk_scenario_stages_scenario_id_scenarios FOREIGN KEY(scenario_id) REFERENCES scenarios (id) ON DELETE CASCADE, 
    CONSTRAINT uq_scenario_stages_code UNIQUE (scenario_id, code), 
    CONSTRAINT uq_scenario_stages_position UNIQUE (scenario_id, position), 
    CONSTRAINT uq_scenario_stages_id_scenario UNIQUE (id, scenario_id), 
    CONSTRAINT ck_scenario_stages_kind_valid CHECK (kind IN ('backlog', 'work', 'done')), 
    CONSTRAINT ck_scenario_stages_position_non_negative CHECK (position >= 0), 
    CONSTRAINT ck_scenario_stages_wip_limit_positive CHECK (default_wip_limit IS NULL OR default_wip_limit >= 1), 
    CONSTRAINT ck_scenario_stages_wip_limit_only_for_work CHECK (kind = 'work' OR default_wip_limit IS NULL)
);

CREATE TABLE scenario_cards (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    scenario_id UUID NOT NULL, 
    number SMALLINT NOT NULL, 
    title VARCHAR(200) NOT NULL, 
    value NUMERIC(10, 2) NOT NULL, 
    is_emergency BOOLEAN DEFAULT false NOT NULL, 
    CONSTRAINT pk_scenario_cards PRIMARY KEY (id), 
    CONSTRAINT fk_scenario_cards_scenario_id_scenarios FOREIGN KEY(scenario_id) REFERENCES scenarios (id) ON DELETE CASCADE, 
    CONSTRAINT uq_scenario_cards_number UNIQUE (scenario_id, number), 
    CONSTRAINT uq_scenario_cards_id_scenario UNIQUE (id, scenario_id), 
    CONSTRAINT ck_scenario_cards_number_non_negative CHECK (number >= 0), 
    CONSTRAINT ck_scenario_cards_value_non_negative CHECK (value >= 0)
);

CREATE TABLE scenario_card_work (
    scenario_card_id UUID NOT NULL, 
    stage_id UUID NOT NULL, 
    scenario_id UUID NOT NULL, 
    squares SMALLINT NOT NULL, 
    CONSTRAINT pk_scenario_card_work PRIMARY KEY (scenario_card_id, stage_id), 
    CONSTRAINT fk_scenario_card_work_card FOREIGN KEY(scenario_card_id, scenario_id) REFERENCES scenario_cards (id, scenario_id) ON DELETE CASCADE, 
    CONSTRAINT fk_scenario_card_work_stage FOREIGN KEY(stage_id, scenario_id) REFERENCES scenario_stages (id, scenario_id) ON DELETE CASCADE, 
    CONSTRAINT ck_scenario_card_work_squares_positive CHECK (squares >= 1)
);

CREATE TABLE scenario_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    scenario_id UUID NOT NULL, 
    code VARCHAR(40) NOT NULL, 
    day SMALLINT NOT NULL, 
    title VARCHAR(120) NOT NULL, 
    description TEXT NOT NULL, 
    effect VARCHAR(14) NOT NULL, 
    effect_amount SMALLINT, 
    CONSTRAINT pk_scenario_events PRIMARY KEY (id), 
    CONSTRAINT fk_scenario_events_scenario_id_scenarios FOREIGN KEY(scenario_id) REFERENCES scenarios (id) ON DELETE CASCADE, 
    CONSTRAINT uq_scenario_events_code UNIQUE (scenario_id, code), 
    CONSTRAINT uq_scenario_events_id_scenario UNIQUE (id, scenario_id), 
    CONSTRAINT ck_scenario_events_effect_valid CHECK (effect IN ('none', 'pull_cards', 'block_top_card', 'dev_roll_bonus', 'emergency_card')), 
    CONSTRAINT ck_scenario_events_day_positive CHECK (day >= 1), 
    CONSTRAINT ck_scenario_events_amount_valid CHECK (effect_amount IS NULL OR effect_amount >= 0)
);

CREATE INDEX ix_scenario_events_scenario_id_day ON scenario_events (scenario_id, day);

CREATE TABLE facilitators (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    email VARCHAR(254) NOT NULL, 
    display_name VARCHAR(80) NOT NULL, 
    password_hash VARCHAR(255) NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_facilitators PRIMARY KEY (id), 
    CONSTRAINT uq_facilitators_email UNIQUE (email), 
    CONSTRAINT ck_facilitators_email_lowercase CHECK (email = lower(email)), 
    CONSTRAINT ck_facilitators_email_has_at CHECK (position('@' IN email) > 1), 
    CONSTRAINT ck_facilitators_password_hashed CHECK (password_hash ~ '^\$(argon2(id|i|d)|2[aby])\$')
);

CREATE TABLE game_sessions (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    facilitator_id UUID NOT NULL, 
    scenario_id UUID NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    join_code VARCHAR(6) NOT NULL, 
    status VARCHAR(8) DEFAULT 'lobby' NOT NULL, 
    current_day SMALLINT DEFAULT '0' NOT NULL, 
    wip_limits_enabled BOOLEAN DEFAULT false NOT NULL, 
    lead_time_convention VARCHAR(10) DEFAULT 'inclusive' NOT NULL, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_game_sessions PRIMARY KEY (id), 
    CONSTRAINT fk_game_sessions_facilitator_id_facilitators FOREIGN KEY(facilitator_id) REFERENCES facilitators (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_game_sessions_scenario_id_scenarios FOREIGN KEY(scenario_id) REFERENCES scenarios (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_game_sessions_join_code UNIQUE (join_code), 
    CONSTRAINT ck_game_sessions_status_valid CHECK (status IN ('lobby', 'running', 'paused', 'finished')), 
    CONSTRAINT ck_game_sessions_lead_time_convention_valid CHECK (lead_time_convention IN ('inclusive', 'difference')), 
    CONSTRAINT ck_game_sessions_join_code_format CHECK (join_code ~ '^[A-Z0-9]{6}$'), 
    CONSTRAINT ck_game_sessions_current_day_non_negative CHECK (current_day >= 0), 
    CONSTRAINT ck_game_sessions_finished_after_started CHECK (finished_at IS NULL OR started_at IS NOT NULL)
);

CREATE INDEX ix_game_sessions_facilitator_id ON game_sessions (facilitator_id);

CREATE TABLE session_stage_limits (
    session_id UUID NOT NULL, 
    stage_id UUID NOT NULL, 
    wip_limit SMALLINT NOT NULL, 
    CONSTRAINT pk_session_stage_limits PRIMARY KEY (session_id, stage_id), 
    CONSTRAINT fk_session_stage_limits_session_id_game_sessions FOREIGN KEY(session_id) REFERENCES game_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_session_stage_limits_stage_id_scenario_stages FOREIGN KEY(stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT ck_session_stage_limits_wip_limit_positive CHECK (wip_limit >= 1)
);

CREATE TABLE teams (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    session_id UUID NOT NULL, 
    name VARCHAR(60) NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_teams PRIMARY KEY (id), 
    CONSTRAINT fk_teams_session_id_game_sessions FOREIGN KEY(session_id) REFERENCES game_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT uq_teams_session_name UNIQUE (session_id, name), 
    CONSTRAINT uq_teams_id_session UNIQUE (id, session_id)
);

CREATE TABLE participants (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    session_id UUID NOT NULL, 
    team_id UUID, 
    display_name VARCHAR(60) NOT NULL, 
    role VARCHAR(12) DEFAULT 'player' NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    consent_given_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    joined_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_participants PRIMARY KEY (id), 
    CONSTRAINT fk_participants_session_id_game_sessions FOREIGN KEY(session_id) REFERENCES game_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_participants_team_id_teams FOREIGN KEY(team_id, session_id) REFERENCES teams (id, session_id), 
    CONSTRAINT uq_participants_session_name UNIQUE (session_id, display_name), 
    CONSTRAINT uq_participants_token_hash UNIQUE (token_hash), 
    CONSTRAINT ck_participants_role_valid CHECK (role IN ('player', 'scrum_master')), 
    CONSTRAINT ck_participants_token_hash_sha256 CHECK (token_hash ~ '^[0-9a-f]{64}$'), 
    CONSTRAINT ck_participants_display_name_not_blank CHECK (length(trim(display_name)) >= 1)
);

CREATE INDEX ix_participants_team_id ON participants (team_id);

CREATE TABLE cards (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    team_id UUID NOT NULL, 
    scenario_card_id UUID NOT NULL, 
    stage_id UUID NOT NULL, 
    stage_state VARCHAR(11), 
    is_blocked BOOLEAN DEFAULT false NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_cards PRIMARY KEY (id), 
    CONSTRAINT fk_cards_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE CASCADE, 
    CONSTRAINT fk_cards_scenario_card_id_scenario_cards FOREIGN KEY(scenario_card_id) REFERENCES scenario_cards (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_cards_stage_id_scenario_stages FOREIGN KEY(stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_cards_team_scenario_card UNIQUE (team_id, scenario_card_id), 
    CONSTRAINT uq_cards_id_team UNIQUE (id, team_id), 
    CONSTRAINT ck_cards_stage_state_valid CHECK (stage_state IN ('in_progress', 'ready'))
);

CREATE INDEX ix_cards_team_id_stage_id ON cards (team_id, stage_id);

CREATE INDEX ix_cards_scenario_card_id ON cards (scenario_card_id);

CREATE TABLE card_work (
    card_id UUID NOT NULL, 
    stage_id UUID NOT NULL, 
    squares_left SMALLINT NOT NULL, 
    CONSTRAINT pk_card_work PRIMARY KEY (card_id, stage_id), 
    CONSTRAINT fk_card_work_card_id_cards FOREIGN KEY(card_id) REFERENCES cards (id) ON DELETE CASCADE, 
    CONSTRAINT fk_card_work_stage_id_scenario_stages FOREIGN KEY(stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT ck_card_work_squares_left_non_negative CHECK (squares_left >= 0)
);

CREATE TABLE game_events (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    session_id UUID NOT NULL, 
    scenario_event_id UUID, 
    day SMALLINT NOT NULL, 
    title VARCHAR(120) NOT NULL, 
    description TEXT NOT NULL, 
    source VARCHAR(8) NOT NULL, 
    status VARCHAR(9) DEFAULT 'proposed' NOT NULL, 
    confirmed_by UUID, 
    confirmed_at TIMESTAMP WITH TIME ZONE, 
    applied_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_game_events PRIMARY KEY (id), 
    CONSTRAINT fk_game_events_session_id_game_sessions FOREIGN KEY(session_id) REFERENCES game_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_game_events_scenario_event_id_scenario_events FOREIGN KEY(scenario_event_id) REFERENCES scenario_events (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_game_events_confirmed_by_facilitators FOREIGN KEY(confirmed_by) REFERENCES facilitators (id) ON DELETE SET NULL, 
    CONSTRAINT uq_game_events_session_scenario_event UNIQUE (session_id, scenario_event_id), 
    CONSTRAINT ck_game_events_source_valid CHECK (source IN ('template', 'ai', 'manual')), 
    CONSTRAINT ck_game_events_status_valid CHECK (status IN ('proposed', 'confirmed', 'applied', 'dismissed')), 
    CONSTRAINT ck_game_events_day_positive CHECK (day >= 1), 
    CONSTRAINT ck_game_events_confirmed_has_timestamp CHECK (status NOT IN ('confirmed', 'applied') OR confirmed_at IS NOT NULL), 
    CONSTRAINT ck_game_events_applied_has_timestamp CHECK (status <> 'applied' OR applied_at IS NOT NULL), 
    CONSTRAINT ck_game_events_template_event_has_origin CHECK (source <> 'template' OR scenario_event_id IS NOT NULL)
);

CREATE INDEX ix_game_events_session_id_day ON game_events (session_id, day);

CREATE TABLE survey_responses (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    participant_id UUID NOT NULL, 
    phase VARCHAR(4) NOT NULL, 
    confidence SMALLINT NOT NULL, 
    submitted_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_survey_responses PRIMARY KEY (id), 
    CONSTRAINT fk_survey_responses_participant_id_participants FOREIGN KEY(participant_id) REFERENCES participants (id) ON DELETE CASCADE, 
    CONSTRAINT uq_survey_responses_phase UNIQUE (participant_id, phase), 
    CONSTRAINT ck_survey_responses_phase_valid CHECK (phase IN ('pre', 'post')), 
    CONSTRAINT ck_survey_responses_confidence_range CHECK (confidence BETWEEN 1 AND 5)
);

CREATE TABLE ai_drafts (
    id UUID DEFAULT gen_random_uuid() NOT NULL, 
    session_id UUID NOT NULL, 
    team_id UUID, 
    kind VARCHAR(14) NOT NULL, 
    prompt TEXT NOT NULL, 
    content TEXT NOT NULL, 
    model VARCHAR(64) NOT NULL, 
    status VARCHAR(8) DEFAULT 'draft' NOT NULL, 
    reviewed_by UUID, 
    reviewed_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_ai_drafts PRIMARY KEY (id), 
    CONSTRAINT fk_ai_drafts_session_id_game_sessions FOREIGN KEY(session_id) REFERENCES game_sessions (id) ON DELETE CASCADE, 
    CONSTRAINT fk_ai_drafts_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE SET NULL, 
    CONSTRAINT fk_ai_drafts_reviewed_by_facilitators FOREIGN KEY(reviewed_by) REFERENCES facilitators (id) ON DELETE SET NULL, 
    CONSTRAINT ck_ai_drafts_kind_valid CHECK (kind IN ('event', 'retro_feedback')), 
    CONSTRAINT ck_ai_drafts_status_valid CHECK (status IN ('draft', 'approved', 'rejected')), 
    CONSTRAINT ck_ai_drafts_reviewed_has_reviewer CHECK (status = 'draft' OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL))
);

CREATE INDEX ix_ai_drafts_session_id_kind ON ai_drafts (session_id, kind);

CREATE TABLE card_movements (
    id BIGINT GENERATED ALWAYS AS IDENTITY, 
    team_id UUID NOT NULL, 
    card_id UUID NOT NULL, 
    day SMALLINT NOT NULL, 
    from_stage_id UUID, 
    from_state VARCHAR(11), 
    to_stage_id UUID NOT NULL, 
    to_state VARCHAR(11), 
    actor_participant_id UUID, 
    actor_facilitator_id UUID, 
    request_id UUID NOT NULL, 
    is_manual BOOLEAN DEFAULT false NOT NULL, 
    comment TEXT, 
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_card_movements PRIMARY KEY (id), 
    CONSTRAINT fk_card_movements_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE CASCADE, 
    CONSTRAINT fk_card_movements_card_id_cards FOREIGN KEY(card_id, team_id) REFERENCES cards (id, team_id) ON DELETE CASCADE, 
    CONSTRAINT fk_card_movements_from_stage_id_scenario_stages FOREIGN KEY(from_stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_card_movements_to_stage_id_scenario_stages FOREIGN KEY(to_stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_card_movements_actor_participant_id_participants FOREIGN KEY(actor_participant_id) REFERENCES participants (id) ON DELETE SET NULL, 
    CONSTRAINT fk_card_movements_actor_facilitator_id_facilitators FOREIGN KEY(actor_facilitator_id) REFERENCES facilitators (id) ON DELETE SET NULL, 
    CONSTRAINT uq_card_movements_request UNIQUE (team_id, request_id), 
    CONSTRAINT ck_card_movements_from_state_valid CHECK (from_state IN ('in_progress', 'ready')), 
    CONSTRAINT ck_card_movements_to_state_valid CHECK (to_state IN ('in_progress', 'ready')), 
    CONSTRAINT ck_card_movements_day_positive CHECK (day >= 1), 
    CONSTRAINT ck_card_movements_single_actor CHECK (num_nonnulls(actor_participant_id, actor_facilitator_id) <= 1), 
    CONSTRAINT ck_card_movements_manual_needs_comment_and_facilitator CHECK (NOT is_manual OR (comment IS NOT NULL AND actor_facilitator_id IS NOT NULL))
);

CREATE INDEX ix_card_movements_card_id_day ON card_movements (card_id, day);

CREATE INDEX ix_card_movements_team_id_day ON card_movements (team_id, day);

CREATE TABLE dice_rolls (
    id BIGINT GENERATED ALWAYS AS IDENTITY, 
    team_id UUID NOT NULL, 
    stage_id UUID NOT NULL, 
    day SMALLINT NOT NULL, 
    value SMALLINT NOT NULL, 
    rolled_by UUID, 
    request_id UUID NOT NULL, 
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_dice_rolls PRIMARY KEY (id), 
    CONSTRAINT fk_dice_rolls_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE CASCADE, 
    CONSTRAINT fk_dice_rolls_stage_id_scenario_stages FOREIGN KEY(stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_dice_rolls_rolled_by_participants FOREIGN KEY(rolled_by) REFERENCES participants (id) ON DELETE SET NULL, 
    CONSTRAINT uq_dice_rolls_team_stage_day UNIQUE (team_id, stage_id, day), 
    CONSTRAINT uq_dice_rolls_request UNIQUE (team_id, request_id), 
    CONSTRAINT ck_dice_rolls_value_range CHECK (value BETWEEN 1 AND 6), 
    CONSTRAINT ck_dice_rolls_day_positive CHECK (day >= 1)
);

CREATE TABLE point_spends (
    id BIGINT GENERATED ALWAYS AS IDENTITY, 
    team_id UUID NOT NULL, 
    card_id UUID NOT NULL, 
    day SMALLINT NOT NULL, 
    source_stage_id UUID NOT NULL, 
    target_stage_id UUID NOT NULL, 
    points_spent SMALLINT NOT NULL, 
    squares_crossed SMALLINT NOT NULL, 
    actor_participant_id UUID, 
    request_id UUID NOT NULL, 
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_point_spends PRIMARY KEY (id), 
    CONSTRAINT fk_point_spends_team_id_teams FOREIGN KEY(team_id) REFERENCES teams (id) ON DELETE CASCADE, 
    CONSTRAINT fk_point_spends_card_id_cards FOREIGN KEY(card_id, team_id) REFERENCES cards (id, team_id) ON DELETE CASCADE, 
    CONSTRAINT fk_point_spends_source_stage_id_scenario_stages FOREIGN KEY(source_stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_point_spends_target_stage_id_scenario_stages FOREIGN KEY(target_stage_id) REFERENCES scenario_stages (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_point_spends_actor_participant_id_participants FOREIGN KEY(actor_participant_id) REFERENCES participants (id) ON DELETE SET NULL, 
    CONSTRAINT uq_point_spends_request UNIQUE (team_id, request_id), 
    CONSTRAINT ck_point_spends_day_positive CHECK (day >= 1), 
    CONSTRAINT ck_point_spends_points_positive CHECK (points_spent >= 1), 
    CONSTRAINT ck_point_spends_half_value_rule CHECK (squares_crossed = CASE WHEN source_stage_id = target_stage_id THEN points_spent ELSE points_spent / 2 END)
);

CREATE INDEX ix_point_spends_card_id ON point_spends (card_id);

CREATE INDEX ix_point_spends_team_id_day ON point_spends (team_id, day);

INSERT INTO alembic_version (version_num) VALUES ('0001') RETURNING alembic_version.version_num;

-- Running upgrade 0001 -> 0002

CREATE FUNCTION forbid_modification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- Deleting a whole session or team cascades into the logs (and anonymises actors when a
    -- participant is removed). Those changes arrive from a foreign-key trigger, one level deep.
    IF pg_trigger_depth() > 1 THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION '% on % is not allowed: the table is append-only', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END
$$;

CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END
$$;

CREATE FUNCTION apply_card_movement() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.from_stage_id IS NULL THEN
        -- A card entering the board directly (for example the emergency card). That can only be
        -- its first movement. The card is locked first, so a concurrent first movement is visible
        -- to the check below (each statement takes a fresh snapshot) once its lock is released.
        PERFORM FROM cards WHERE id = NEW.card_id FOR NO KEY UPDATE;
        IF EXISTS (SELECT FROM card_movements WHERE card_id = NEW.card_id AND id <> NEW.id) THEN
            RAISE EXCEPTION 'card % is already on the board: the movement must say where it starts',
                NEW.card_id
                USING ERRCODE = 'check_violation';
        END IF;
        UPDATE cards SET stage_id = NEW.to_stage_id, stage_state = NEW.to_state
         WHERE id = NEW.card_id;
        RETURN NEW;
    END IF;

    UPDATE cards SET stage_id = NEW.to_stage_id, stage_state = NEW.to_state
     WHERE id = NEW.card_id
       AND stage_id = NEW.from_stage_id
       AND stage_state IS NOT DISTINCT FROM NEW.from_state;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'card % is not where the movement says it starts', NEW.card_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION mask_email(address text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT left(split_part(address, '@', 1), 1) || '***@' || split_part(address, '@', 2)
$$;

CREATE TRIGGER card_movements_append_only BEFORE UPDATE OR DELETE ON card_movements FOR EACH ROW EXECUTE FUNCTION forbid_modification();

CREATE TRIGGER dice_rolls_append_only BEFORE UPDATE OR DELETE ON dice_rolls FOR EACH ROW EXECUTE FUNCTION forbid_modification();

CREATE TRIGGER point_spends_append_only BEFORE UPDATE OR DELETE ON point_spends FOR EACH ROW EXECUTE FUNCTION forbid_modification();

CREATE TRIGGER facilitators_set_updated_at BEFORE UPDATE ON facilitators FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER game_sessions_set_updated_at BEFORE UPDATE ON game_sessions FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER cards_set_updated_at BEFORE UPDATE ON cards FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER card_movements_apply AFTER INSERT ON card_movements FOR EACH ROW EXECUTE FUNCTION apply_card_movement();

CREATE VIEW facilitators_masked AS
SELECT id, display_name, mask_email(email) AS email_masked, is_active, created_at
  FROM facilitators;

CREATE VIEW card_flow AS
WITH moves AS (
    SELECT m.card_id,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE (m.from_stage_id IS NULL OR fs.kind = 'backlog') AND ts.kind <> 'backlog'
           ))[1] AS last_pull_day,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE ts.kind = 'done' AND fs.kind IS DISTINCT FROM 'done'
           ))[1] AS last_done_day
      FROM card_movements m
      LEFT JOIN scenario_stages fs ON fs.id = m.from_stage_id
      JOIN scenario_stages ts ON ts.id = m.to_stage_id
     GROUP BY m.card_id
),
flow AS (
    SELECT c.id AS card_id,
           c.team_id,
           c.scenario_card_id,
           CASE WHEN cs.kind <> 'backlog' THEN mv.last_pull_day END AS pulled_day,
           CASE WHEN cs.kind = 'done' THEN mv.last_done_day END AS done_day
      FROM cards c
      JOIN scenario_stages cs ON cs.id = c.stage_id
      LEFT JOIN moves mv ON mv.card_id = c.id
)
SELECT f.card_id,
       f.team_id,
       t.session_id,
       sc.number AS card_number,
       sc.title,
       sc.value,
       sc.is_emergency,
       f.pulled_day,
       f.done_day,
       CASE
           WHEN f.pulled_day IS NOT NULL AND f.done_day IS NOT NULL
           THEN f.done_day - f.pulled_day
                + CASE gs.lead_time_convention WHEN 'inclusive' THEN 1 ELSE 0 END
       END AS lead_time_days
  FROM flow f
  JOIN teams t ON t.id = f.team_id
  JOIN game_sessions gs ON gs.id = t.session_id
  JOIN scenario_cards sc ON sc.id = f.scenario_card_id;

CREATE VIEW card_daily_state AS
SELECT f.card_id,
       f.team_id,
       d.day,
       st.code AS stage_code,
       latest.to_state AS stage_state
  FROM card_flow f
 CROSS JOIN LATERAL generate_series(
           CAST(f.pulled_day AS integer),
           CAST(COALESCE(f.done_day,
                         (SELECT gs.current_day FROM game_sessions gs
                           WHERE gs.id = f.session_id)) AS integer)
       ) AS d(day)
 CROSS JOIN LATERAL (
       SELECT m.to_stage_id, m.to_state
         FROM card_movements m
        WHERE m.card_id = f.card_id AND m.day <= d.day
        ORDER BY m.id DESC
        LIMIT 1
       ) AS latest
  JOIN scenario_stages st ON st.id = latest.to_stage_id;

CREATE VIEW team_results AS
SELECT t.id AS team_id,
       t.session_id,
       t.name AS team_name,
       count(f.card_id) FILTER (WHERE f.done_day IS NOT NULL) AS done_cards,
       COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) AS money_earned,
       round(avg(f.lead_time_days) FILTER (WHERE f.done_day IS NOT NULL), 2) AS avg_lead_time_days,
       rank() OVER (
           PARTITION BY t.session_id
           ORDER BY COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) DESC
       ) AS money_rank
  FROM teams t
  LEFT JOIN card_flow f ON f.team_id = t.id
 GROUP BY t.id, t.session_id, t.name;

UPDATE alembic_version SET version_num='0002' WHERE alembic_version.version_num = '0001';

-- Running upgrade 0002 -> 0003

DO $$
DECLARE
    role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['app_read', 'app_write', 'app_admin'] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE format(
                'CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE', role_name
            );
        END IF;
    END LOOP;
END
$$;

GRANT app_read TO app_write;

DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'agilesim_app') THEN
        GRANT app_write TO agilesim_app;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO app_read, app_write;

GRANT USAGE, CREATE ON SCHEMA public TO app_admin;

GRANT SELECT ON scenarios, scenario_stages, scenario_cards, scenario_card_work, scenario_events, game_sessions, session_stage_limits, teams, participants, cards, card_work, game_events, survey_responses, ai_drafts, card_movements, dice_rolls, point_spends, facilitators_masked, card_flow, card_daily_state, team_results TO app_read;

GRANT SELECT (id, display_name, is_active, created_at, updated_at) ON facilitators TO app_read;

GRANT INSERT, UPDATE, DELETE ON game_sessions, session_stage_limits, teams, participants, cards, card_work, game_events, survey_responses, ai_drafts TO app_write;

GRANT INSERT ON card_movements, dice_rolls, point_spends TO app_write;

GRANT SELECT, INSERT, UPDATE ON facilitators TO app_write;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO app_admin;

UPDATE alembic_version SET version_num='0003' WHERE alembic_version.version_num = '0002';

-- Running upgrade 0003 -> 0004

INSERT INTO scenarios (code, version, kind, name)
VALUES ('startup-flow', 1, 'kanban', 'Startup Flow (Kanban)');

INSERT INTO scenario_stages (scenario_id, code, name, kind, position, default_wip_limit)
SELECT s.id, v.code, v.name, v.kind, v.position, v.wip_limit
  FROM scenarios s,
       (VALUES ('backlog', 'Backlog', 'backlog', 0, NULL),
               ('analysis', 'Analysis', 'work', 1, 2),
               ('development', 'Development', 'work', 2, 3),
               ('testing', 'Testing', 'work', 3, 2),
               ('done', 'Done', 'done', 4, NULL)) AS v(code, name, kind, position, wip_limit)
 WHERE s.code = 'startup-flow' AND s.version = 1;

INSERT INTO scenario_events (scenario_id, code, day, title, description, effect, effect_amount)
SELECT s.id, v.code, v.day, v.title, v.description, v.effect, v.amount
  FROM scenarios s,
       (VALUES
          ('marketing_push', 2, 'Marketing push',
           'Pull three more cards (ID-106, ID-107, ID-108) into work regardless of the load.',
           'pull_cards', 3),
          ('integration_error', 3, 'Integration error',
           'The most valuable card in Development is BLOCKED until 3 full Development points '
           'are spent on it.',
           'block_top_card', 3),
          ('testing_pile_up', 4, 'Testing pile-up',
           'Many cards reach Testing, but the team has one die for Testing.',
           'none', NULL),
          ('technical_debt', 6, 'Technical debt',
           'The team may spend the whole Development roll on refactoring; later Development '
           'rolls get +1.',
           'dev_roll_bonus', 1),
          ('critical_bug', 7, 'Critical bug',
           'An emergency card worth $0 enters outside the WIP limits; all dice go to it.',
           'emergency_card', 0)
       ) AS v(code, day, title, description, effect, amount)
 WHERE s.code = 'startup-flow' AND s.version = 1;

UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';

-- Running upgrade 0004 -> 0005

CREATE FUNCTION mask_name(full_name text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT left(btrim(full_name), 1) || '***'
$$;

DROP VIEW facilitators_masked;

CREATE VIEW facilitators_masked AS
SELECT id,
       mask_name(display_name) AS display_name_masked,
       mask_email(email) AS email_masked,
       is_active,
       created_at
  FROM facilitators;

CREATE VIEW participants_masked AS
SELECT id,
       session_id,
       team_id,
       mask_name(display_name) AS display_name_masked,
       role,
       consent_given_at,
       joined_at
  FROM participants;

GRANT SELECT ON facilitators_masked, participants_masked TO app_read;

GRANT ALL PRIVILEGES ON facilitators_masked, participants_masked TO app_admin;

REVOKE SELECT (display_name) ON facilitators FROM app_read;

REVOKE SELECT ON participants FROM app_read;

GRANT SELECT (id, session_id, team_id, role, consent_given_at, joined_at) ON participants TO app_read;

GRANT SELECT ON participants TO app_write;

CREATE INDEX ix_card_movements_actor_participant_id ON card_movements (actor_participant_id);

CREATE INDEX ix_dice_rolls_rolled_by ON dice_rolls (rolled_by);

CREATE INDEX ix_point_spends_actor_participant_id ON point_spends (actor_participant_id);

ALTER TABLE facilitators DROP CONSTRAINT ck_facilitators_password_hashed;

ALTER TABLE facilitators ADD CONSTRAINT ck_facilitators_password_hashed CHECK (password_hash ~ '^(\$argon2(id|i|d)\$v=[0-9]+\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+|\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53})$');

UPDATE alembic_version SET version_num='0005' WHERE alembic_version.version_num = '0004';

-- Running upgrade 0005 -> 0006

UPDATE scenario_events SET description = 'Pull the three most valuable cards from the backlog into Analysis, regardless of the load.' WHERE code = 'marketing_push' AND scenario_id IN (SELECT id FROM scenarios WHERE code = 'startup-flow' AND version = 1);

UPDATE alembic_version SET version_num='0006' WHERE alembic_version.version_num = '0005';

-- Running upgrade 0006 -> 0007

ALTER TABLE game_sessions ALTER COLUMN lead_time_convention SET DEFAULT 'difference';

ALTER TABLE game_sessions ADD COLUMN cycle_time_definition VARCHAR(7) DEFAULT 'active' NOT NULL;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_cycle_time_definition_valid CHECK (cycle_time_definition IN ('active', 'elapsed'));

CREATE OR REPLACE VIEW card_flow AS
WITH moves AS (
    SELECT m.card_id,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE (m.from_stage_id IS NULL OR fs.kind = 'backlog') AND ts.kind <> 'backlog'
           ))[1] AS last_pull_day,
           (array_agg(m.day ORDER BY m.id DESC) FILTER (
               WHERE ts.kind = 'done' AND fs.kind IS DISTINCT FROM 'done'
           ))[1] AS last_done_day
      FROM card_movements m
      LEFT JOIN scenario_stages fs ON fs.id = m.from_stage_id
      JOIN scenario_stages ts ON ts.id = m.to_stage_id
     GROUP BY m.card_id
),
flow AS (
    SELECT c.id AS card_id,
           c.team_id,
           c.scenario_card_id,
           CASE WHEN cs.kind <> 'backlog' THEN mv.last_pull_day END AS pulled_day,
           CASE WHEN cs.kind = 'done' THEN mv.last_done_day END AS done_day
      FROM cards c
      JOIN scenario_stages cs ON cs.id = c.stage_id
      LEFT JOIN moves mv ON mv.card_id = c.id
)
SELECT f.card_id,
       f.team_id,
       t.session_id,
       sc.number AS card_number,
       sc.title,
       sc.value,
       sc.is_emergency,
       f.pulled_day,
       f.done_day,
       CASE
           WHEN f.pulled_day IS NOT NULL AND f.done_day IS NOT NULL
           THEN f.done_day - f.pulled_day
                + CASE gs.lead_time_convention WHEN 'inclusive' THEN 1 ELSE 0 END
       END AS lead_time_days,
       CASE
           WHEN f.pulled_day IS NOT NULL AND f.done_day IS NOT NULL
           THEN CAST(f.done_day - f.pulled_day
                     + CASE gs.lead_time_convention WHEN 'inclusive' THEN 1 ELSE 0 END
                     - CASE gs.cycle_time_definition WHEN 'active' THEN waiting.days ELSE 0 END
                     AS integer)
       END AS cycle_time_days
  FROM flow f
  JOIN teams t ON t.id = f.team_id
  JOIN game_sessions gs ON gs.id = t.session_id
  JOIN scenario_cards sc ON sc.id = f.scenario_card_id
  LEFT JOIN LATERAL (
       SELECT count(*) AS days
         FROM generate_series(CAST(f.pulled_day AS integer) + 1,
                              CAST(f.done_day AS integer) - 1) AS d(day)
        WHERE EXISTS (
              SELECT 1
                FROM (SELECT m.day, m.to_state
                        FROM card_movements m
                       WHERE m.card_id = f.card_id AND m.day <= d.day
                       ORDER BY m.id DESC
                       LIMIT 1) AS latest
               WHERE latest.day < d.day AND latest.to_state = 'ready')
       ) AS waiting ON true;

CREATE OR REPLACE VIEW team_results AS
SELECT t.id AS team_id,
       t.session_id,
       t.name AS team_name,
       count(f.card_id) FILTER (WHERE f.done_day IS NOT NULL) AS done_cards,
       COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) AS money_earned,
       round(avg(f.lead_time_days) FILTER (WHERE f.done_day IS NOT NULL), 2) AS avg_lead_time_days,
       rank() OVER (
           PARTITION BY t.session_id
           ORDER BY COALESCE(sum(f.value) FILTER (WHERE f.done_day IS NOT NULL), 0) DESC
       ) AS money_rank,
       round(avg(f.cycle_time_days) FILTER (WHERE f.done_day IS NOT NULL), 2)
           AS avg_cycle_time_days
  FROM teams t
  LEFT JOIN card_flow f ON f.team_id = t.id
 GROUP BY t.id, t.session_id, t.name;

UPDATE alembic_version SET version_num='0007' WHERE alembic_version.version_num = '0006';

-- Running upgrade 0007 -> 0008

ALTER TABLE scenario_events ADD COLUMN effect_card_numbers SMALLINT[];

UPDATE scenario_events SET effect_card_numbers = '{107,108,106}', description = 'Pull the cards ID-107 and ID-108 into Analysis, and ID-106 if it is still in the backlog, regardless of the load.' WHERE code = 'marketing_push' AND scenario_id IN (SELECT id FROM scenarios WHERE code = 'startup-flow' AND version = 1);

UPDATE alembic_version SET version_num='0008' WHERE alembic_version.version_num = '0007';

-- Running upgrade 0008 -> 0009

ALTER TABLE game_sessions ADD COLUMN help_opened INTEGER DEFAULT 0 NOT NULL;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_help_opened_non_negative CHECK (help_opened >= 0);

UPDATE alembic_version SET version_num='0009' WHERE alembic_version.version_num = '0008';

-- Running upgrade 0009 -> 0010

ALTER TABLE game_sessions ADD COLUMN timer_ends_at TIMESTAMP WITH TIME ZONE;

UPDATE alembic_version SET version_num='0010' WHERE alembic_version.version_num = '0009';

-- Running upgrade 0010 -> 0011

ALTER TABLE game_sessions ADD COLUMN paused_at TIMESTAMP WITH TIME ZONE;

UPDATE alembic_version SET version_num='0011' WHERE alembic_version.version_num = '0010';

-- Running upgrade 0011 -> 0012

ALTER TABLE teams ADD COLUMN refactored_on_day SMALLINT;

ALTER TABLE teams ADD CONSTRAINT ck_teams_refactored_on_day_positive CHECK (refactored_on_day >= 1);

UPDATE alembic_version SET version_num='0012' WHERE alembic_version.version_num = '0011';

-- Running upgrade 0012 -> 0013

ALTER TABLE scenario_cards ADD COLUMN start_stage_code VARCHAR(32);

ALTER TABLE scenario_cards ADD COLUMN start_state VARCHAR(11);

ALTER TABLE scenario_cards ADD CONSTRAINT ck_scenario_cards_start_state_valid CHECK (start_state IN ('in_progress', 'ready'));

ALTER TABLE scenario_cards ADD CONSTRAINT ck_scenario_cards_start_position_complete CHECK ((start_stage_code IS NULL) = (start_state IS NULL));

ALTER TABLE game_sessions ADD COLUMN emergency_penalty NUMERIC(10, 2) DEFAULT 0 NOT NULL;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_emergency_penalty_non_negative CHECK (emergency_penalty >= 0);

ALTER TABLE game_sessions ADD COLUMN dev_bonus_capped BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE game_sessions ADD COLUMN ai_free_text BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE game_sessions ADD COLUMN wip_switched_on_day SMALLINT;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_wip_switched_on_day_positive CHECK (wip_switched_on_day >= 1);

ALTER TABLE game_sessions ADD COLUMN state_version BIGINT DEFAULT 0 NOT NULL;

ALTER TABLE teams ADD COLUMN state_version BIGINT DEFAULT 0 NOT NULL;

CREATE SEQUENCE state_version_seq;

CREATE FUNCTION set_state_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.state_version := nextval('state_version_seq');
    RETURN NEW;
END
$$;

CREATE FUNCTION bump_team_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE teams SET state_version = nextval('state_version_seq') WHERE id = NEW.team_id;
    RETURN NULL;
END
$$;

CREATE FUNCTION bump_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = NEW.session_id;
    RETURN NULL;
END
$$;

CREATE FUNCTION bump_session_version_gone() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = OLD.session_id;
    RETURN NULL;
END
$$;

CREATE TRIGGER game_sessions_state_version BEFORE UPDATE ON game_sessions FOR EACH ROW EXECUTE FUNCTION set_state_version();

CREATE TRIGGER teams_refactoring_version BEFORE UPDATE OF refactored_on_day ON teams FOR EACH ROW EXECUTE FUNCTION set_state_version();

CREATE TRIGGER cards_team_version AFTER UPDATE ON cards FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER card_movements_team_version AFTER INSERT ON card_movements FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER dice_rolls_team_version AFTER INSERT ON dice_rolls FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER point_spends_team_version AFTER INSERT ON point_spends FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER game_events_session_version AFTER INSERT OR UPDATE ON game_events FOR EACH ROW EXECUTE FUNCTION bump_session_version();

CREATE TRIGGER participants_session_version AFTER INSERT OR UPDATE ON participants FOR EACH ROW EXECUTE FUNCTION bump_session_version();

CREATE TRIGGER participants_gone_session_version AFTER DELETE ON participants FOR EACH ROW EXECUTE FUNCTION bump_session_version_gone();

CREATE TRIGGER teams_session_version AFTER INSERT ON teams FOR EACH ROW EXECUTE FUNCTION bump_session_version();

GRANT USAGE ON SEQUENCE state_version_seq TO app_write;

GRANT ALL PRIVILEGES ON SEQUENCE state_version_seq TO app_admin;

UPDATE scenario_cards sc
   SET value = v.value
  FROM scenarios s,
       (VALUES (101, 20), (102, 40), (104, 100), (105, 80), (106, 90), (115, 110), (116, 85),
               (118, 20)) AS v(number, value)
 WHERE s.id = sc.scenario_id AND s.code = 'startup-flow' AND sc.number = v.number;

UPDATE scenario_cards sc
   SET start_stage_code = v.stage, start_state = 'in_progress'
  FROM scenarios s,
       (VALUES (101, 'testing'), (102, 'development')) AS v(number, stage)
 WHERE s.id = sc.scenario_id AND s.code = 'startup-flow' AND sc.number = v.number;

DELETE FROM scenario_card_work w
 USING scenario_cards sc, scenario_stages st, scenario_stages start
 WHERE sc.id = w.scenario_card_id AND st.id = w.stage_id
   AND sc.start_stage_code IS NOT NULL
   AND start.scenario_id = sc.scenario_id AND start.code = sc.start_stage_code
   AND st.position < start.position;

DELETE FROM game_sessions WHERE join_code IN ('DEMO01', 'DEMO02');

DELETE FROM facilitators WHERE email = 'demo.facilitator@example.com' AND NOT EXISTS (SELECT 1 FROM game_sessions g WHERE g.facilitator_id = facilitators.id);

UPDATE alembic_version SET version_num='0013' WHERE alembic_version.version_num = '0012';

-- Running upgrade 0013 -> 0014

INSERT INTO scenarios (code, version, kind, name) VALUES ('legoscrum', 1, 'scrum', 'LegoScrum (Scrum)');

ALTER TABLE game_sessions ADD COLUMN sprint_count SMALLINT;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_sprint_count_range CHECK (sprint_count BETWEEN 1 AND 5);

ALTER TABLE game_sessions ADD COLUMN current_sprint SMALLINT;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_current_sprint_positive CHECK (current_sprint >= 1);

ALTER TABLE game_sessions ADD COLUMN sprint_phase VARCHAR(13);

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_sprint_phase_valid CHECK (sprint_phase IN ('planning', 'sprinting', 'review', 'retrospective'));

ALTER TABLE game_sessions ADD COLUMN board_url VARCHAR(500);

ALTER TABLE teams ADD COLUMN capacity SMALLINT;

ALTER TABLE teams ADD CONSTRAINT ck_teams_capacity_positive CHECK (capacity >= 1);

CREATE TABLE backlog_items (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    session_id UUID NOT NULL,
    title VARCHAR(200) NOT NULL,
    story_points SMALLINT NOT NULL,
    priority INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_backlog_items PRIMARY KEY (id),
    CONSTRAINT fk_backlog_items_session_id_game_sessions FOREIGN KEY(session_id)
        REFERENCES game_sessions (id) ON DELETE CASCADE,
    CONSTRAINT ck_backlog_items_story_points_range CHECK (story_points BETWEEN 1 AND 12)
);

CREATE TABLE sprint_items (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    team_id UUID NOT NULL,
    item_id UUID NOT NULL,
    sprint SMALLINT NOT NULL,
    status VARCHAR(8) DEFAULT 'planned' NOT NULL,
    note TEXT,
    reviewed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_sprint_items PRIMARY KEY (id),
    CONSTRAINT fk_sprint_items_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT fk_sprint_items_item_id_backlog_items FOREIGN KEY(item_id)
        REFERENCES backlog_items (id) ON DELETE CASCADE,
    CONSTRAINT uq_sprint_items_item_sprint UNIQUE (item_id, sprint),
    CONSTRAINT ck_sprint_items_sprint_positive CHECK (sprint >= 1),
    CONSTRAINT ck_sprint_items_status_valid CHECK (status IN ('planned', 'accepted', 'rejected')),
    CONSTRAINT ck_sprint_items_review_complete CHECK ((status = 'planned') = (reviewed_at IS NULL))
);

CREATE INDEX ix_backlog_items_session_id ON backlog_items (session_id);

CREATE INDEX ix_sprint_items_team_id ON sprint_items (team_id);

GRANT SELECT ON backlog_items, sprint_items TO app_read;

GRANT SELECT, INSERT, UPDATE, DELETE ON backlog_items, sprint_items TO app_write;

GRANT ALL PRIVILEGES ON backlog_items, sprint_items TO app_admin;

CREATE FUNCTION bump_backlog_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target := OLD.session_id;
    ELSE
        target := NEW.session_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq') WHERE id = target;
    RETURN NULL;
END
$$;

CREATE FUNCTION bump_sprint_session_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    target UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        target := OLD.team_id;
    ELSE
        target := NEW.team_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT session_id FROM teams WHERE id = target);
    RETURN NULL;
END
$$;

CREATE TRIGGER backlog_items_session_version AFTER INSERT OR UPDATE OR DELETE ON backlog_items FOR EACH ROW EXECUTE FUNCTION bump_backlog_session_version();

CREATE TRIGGER sprint_items_session_version AFTER INSERT OR UPDATE OR DELETE ON sprint_items FOR EACH ROW EXECUTE FUNCTION bump_sprint_session_version();

CREATE TRIGGER teams_capacity_version BEFORE UPDATE OF capacity ON teams FOR EACH ROW EXECUTE FUNCTION set_state_version();

UPDATE alembic_version SET version_num='0014' WHERE alembic_version.version_num = '0013';

-- Running upgrade 0014 -> 0015

ALTER TABLE game_events ADD COLUMN effect VARCHAR(14);

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_valid CHECK (effect IN ('none', 'block_top_card', 'skip_roll', 'roll_modifier', 'pull_cards'));

ALTER TABLE game_events ADD COLUMN effect_stage VARCHAR(32);

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_stage_valid CHECK (effect_stage IN ('analysis', 'development', 'testing'));

ALTER TABLE game_events ADD COLUMN effect_amount SMALLINT;

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_amount_range CHECK (effect_amount BETWEEN 1 AND 5);

ALTER TABLE game_events ADD COLUMN effect_points SMALLINT;

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_points_range CHECK (effect_points BETWEEN -6 AND 6);

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_effect_stage_given CHECK (effect IS NULL OR effect NOT IN ('skip_roll', 'roll_modifier') OR effect_stage IS NOT NULL);

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_template_has_no_effect CHECK (source <> 'template' OR effect IS NULL);

ALTER TABLE cards ADD COLUMN unblock_points SMALLINT;

ALTER TABLE cards ADD CONSTRAINT ck_cards_unblock_points_range CHECK (unblock_points BETWEEN 1 AND 6);

ALTER TABLE teams ADD COLUMN board_url VARCHAR(500);

CREATE TRIGGER teams_board_url_version BEFORE UPDATE OF board_url ON teams FOR EACH ROW EXECUTE FUNCTION set_state_version();

UPDATE alembic_version SET version_num='0015' WHERE alembic_version.version_num = '0014';

-- Running upgrade 0015 -> 0016

GRANT INSERT ON scenarios, scenario_stages, scenario_cards, scenario_card_work, scenario_events TO app_write;

UPDATE alembic_version SET version_num='0016' WHERE alembic_version.version_num = '0015';

-- Running upgrade 0016 -> 0017

ALTER TABLE game_sessions ADD COLUMN total_days SMALLINT DEFAULT 8 NOT NULL;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_total_days_range CHECK (total_days BETWEEN 1 AND 30);

ALTER TABLE teams ADD COLUMN current_day SMALLINT DEFAULT 0 NOT NULL;

ALTER TABLE teams ADD CONSTRAINT ck_teams_current_day_non_negative CHECK (current_day >= 0);

ALTER TABLE teams ADD COLUMN finished_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE teams ADD COLUMN captain_id UUID;

ALTER TABLE teams ADD CONSTRAINT fk_teams_captain_id_participants FOREIGN KEY(captain_id) REFERENCES participants (id) ON DELETE SET NULL;

ALTER TABLE teams ADD COLUMN captain_by_facilitator BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE teams ADD COLUMN wip_from_day SMALLINT;

ALTER TABLE teams ADD CONSTRAINT ck_teams_wip_from_day_positive CHECK (wip_from_day >= 1);

CREATE INDEX ix_teams_captain_id ON teams (captain_id);

ALTER TABLE participants ADD COLUMN captain_vote_id UUID;

ALTER TABLE participants ADD CONSTRAINT fk_participants_captain_vote_id_participants FOREIGN KEY(captain_vote_id) REFERENCES participants (id) ON DELETE SET NULL;

CREATE INDEX ix_participants_captain_vote_id ON participants (captain_vote_id);

ALTER TABLE scenarios ADD COLUMN owner_session_id UUID;

ALTER TABLE scenarios ADD CONSTRAINT fk_scenarios_owner_session_id_game_sessions FOREIGN KEY(owner_session_id) REFERENCES game_sessions (id) ON DELETE CASCADE;

ALTER TABLE scenarios DROP CONSTRAINT uq_scenarios_code_version;

CREATE UNIQUE INDEX uq_scenarios_code_version ON scenarios (code, version) WHERE owner_session_id IS NULL;

CREATE UNIQUE INDEX uq_scenarios_owner_session_id ON scenarios (owner_session_id);

ALTER TABLE scenario_cards ADD COLUMN added_during_game BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE game_events DROP CONSTRAINT uq_game_events_session_scenario_event;

ALTER TABLE game_events ADD CONSTRAINT uq_game_events_id_session UNIQUE (id, session_id);

CREATE TABLE game_event_teams (
    event_id UUID NOT NULL,
    team_id UUID NOT NULL,
    session_id UUID NOT NULL,
    day SMALLINT,
    CONSTRAINT pk_game_event_teams PRIMARY KEY (event_id, team_id),
    CONSTRAINT fk_game_event_teams_event FOREIGN KEY(event_id, session_id)
        REFERENCES game_events (id, session_id) ON DELETE CASCADE,
    CONSTRAINT fk_game_event_teams_team FOREIGN KEY(team_id, session_id)
        REFERENCES teams (id, session_id) ON DELETE CASCADE,
    CONSTRAINT ck_game_event_teams_day_positive CHECK (day >= 1)
);

CREATE INDEX ix_game_event_teams_team_id_day ON game_event_teams (team_id, day);

UPDATE teams t SET current_day = g.current_day, wip_from_day = g.wip_switched_on_day, finished_at = CASE WHEN g.status = 'finished' THEN g.finished_at END FROM game_sessions g WHERE g.id = t.session_id;

INSERT INTO game_event_teams (event_id, team_id, session_id, day) SELECT e.id, t.id, e.session_id, CASE WHEN e.status = 'applied' THEN e.day END FROM game_events e JOIN teams t ON t.session_id = e.session_id;

CREATE OR REPLACE VIEW card_daily_state AS
SELECT f.card_id,
       f.team_id,
       d.day,
       st.code AS stage_code,
       latest.to_state AS stage_state
  FROM card_flow f
 CROSS JOIN LATERAL generate_series(
           CAST(f.pulled_day AS integer),
           CAST(COALESCE(f.done_day,
                         (SELECT t.current_day FROM teams t WHERE t.id = f.team_id)) AS integer)
       ) AS d(day)
 CROSS JOIN LATERAL (
       SELECT m.to_stage_id, m.to_state
         FROM card_movements m
        WHERE m.card_id = f.card_id AND m.day <= d.day
        ORDER BY m.id DESC
        LIMIT 1
       ) AS latest
  JOIN scenario_stages st ON st.id = latest.to_stage_id;

CREATE FUNCTION guard_card_list() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    row_scenario UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_scenario := OLD.scenario_id;
    ELSE
        row_scenario := OLD.scenario_id;
        IF NEW.scenario_id IS DISTINCT FROM OLD.scenario_id THEN
            RAISE EXCEPTION 'a row of % cannot move to another scenario', TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    IF pg_trigger_depth() > 1
       OR pg_has_role(current_user, 'app_admin', 'MEMBER')
       OR EXISTS (SELECT FROM pg_class c
                   WHERE c.oid = TG_RELID AND pg_has_role(current_user, c.relowner, 'MEMBER'))
       OR EXISTS (SELECT FROM scenarios s JOIN game_sessions g ON g.id = s.owner_session_id
                   WHERE s.id = row_scenario AND g.status = 'lobby') THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION '% on % is allowed only on the card list of a session in the lobby',
        TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END
$$;

CREATE FUNCTION bump_card_list_version() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    row_scenario UUID;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_scenario := OLD.scenario_id;
    ELSE
        row_scenario := NEW.scenario_id;
    END IF;
    UPDATE game_sessions SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT owner_session_id FROM scenarios WHERE id = row_scenario);
    RETURN NULL;
END
$$;

CREATE TRIGGER teams_play_version BEFORE UPDATE OF current_day, finished_at, captain_id, captain_by_facilitator, wip_from_day ON teams FOR EACH ROW EXECUTE FUNCTION set_state_version();

CREATE TRIGGER cards_new_team_version AFTER INSERT ON cards FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER game_event_teams_team_version AFTER INSERT OR UPDATE ON game_event_teams FOR EACH ROW EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER scenario_cards_guard BEFORE UPDATE OR DELETE ON scenario_cards FOR EACH ROW EXECUTE FUNCTION guard_card_list();

CREATE TRIGGER scenario_card_work_guard BEFORE UPDATE OR DELETE ON scenario_card_work FOR EACH ROW EXECUTE FUNCTION guard_card_list();

CREATE TRIGGER scenario_cards_session_version AFTER INSERT OR UPDATE OR DELETE ON scenario_cards FOR EACH ROW EXECUTE FUNCTION bump_card_list_version();

CREATE TRIGGER scenario_card_work_session_version AFTER INSERT OR UPDATE OR DELETE ON scenario_card_work FOR EACH ROW EXECUTE FUNCTION bump_card_list_version();

GRANT UPDATE, DELETE ON scenario_cards, scenario_card_work TO app_write;

GRANT SELECT ON game_event_teams TO app_read;

GRANT INSERT ON game_event_teams TO app_write;

GRANT UPDATE (day) ON game_event_teams TO app_write;

GRANT ALL PRIVILEGES ON game_event_teams TO app_admin;

UPDATE alembic_version SET version_num='0017' WHERE alembic_version.version_num = '0016';

-- Running upgrade 0017 -> 0018

ALTER TABLE game_sessions ADD COLUMN timer_minutes SMALLINT;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_timer_minutes_range CHECK (timer_minutes BETWEEN 1 AND 240);

ALTER TABLE ai_drafts ADD COLUMN team_day SMALLINT;

ALTER TABLE ai_drafts ADD CONSTRAINT ck_ai_drafts_team_day_range CHECK (team_day BETWEEN 0 AND 30);

CREATE FUNCTION bump_survey_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE teams SET state_version = nextval('state_version_seq')
     WHERE id = (SELECT team_id FROM participants WHERE id = NEW.participant_id);
    IF NOT FOUND THEN
        UPDATE game_sessions SET state_version = nextval('state_version_seq')
         WHERE id = (SELECT session_id FROM participants WHERE id = NEW.participant_id);
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER ai_drafts_feedback_team_version AFTER INSERT OR UPDATE OF status, content ON ai_drafts FOR EACH ROW WHEN (NEW.kind = 'retro_feedback' AND NEW.status = 'approved' AND NEW.team_id IS NOT NULL) EXECUTE FUNCTION bump_team_version();

CREATE TRIGGER survey_responses_version AFTER INSERT OR UPDATE ON survey_responses FOR EACH ROW EXECUTE FUNCTION bump_survey_version();

UPDATE alembic_version SET version_num='0018' WHERE alembic_version.version_num = '0017';

-- Running upgrade 0018 -> 0019

CREATE FUNCTION notify_live_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME = 'teams' THEN
        PERFORM pg_notify('agilesim_live', CAST(json_build_object(
            'scope', 'team', 'id', NEW.id, 'session_id', NEW.session_id) AS text));
    ELSE
        PERFORM pg_notify('agilesim_live', CAST(json_build_object(
            'scope', 'session', 'id', NEW.id, 'session_id', NEW.id) AS text));
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER teams_live_notify AFTER UPDATE ON teams FOR EACH ROW WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) EXECUTE FUNCTION notify_live_change();

CREATE TRIGGER game_sessions_live_notify AFTER UPDATE ON game_sessions FOR EACH ROW WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) EXECUTE FUNCTION notify_live_change();

UPDATE alembic_version SET version_num='0019' WHERE alembic_version.version_num = '0018';

-- Running upgrade 0019 -> 0020

ALTER TABLE game_sessions ADD COLUMN retro_after_day SMALLINT;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_retro_after_day_range CHECK (retro_after_day BETWEEN 1 AND 30);

ALTER TABLE game_sessions ADD COLUMN retro_minutes SMALLINT DEFAULT 15 NOT NULL;

ALTER TABLE game_sessions ADD CONSTRAINT ck_game_sessions_retro_minutes_range CHECK (retro_minutes BETWEEN 1 AND 120);

CREATE TABLE team_retrospectives (
    id UUID DEFAULT gen_random_uuid() NOT NULL,
    team_id UUID NOT NULL,
    number SMALLINT NOT NULL,
    first_day SMALLINT NOT NULL,
    after_day SMALLINT NOT NULL,
    minutes SMALLINT NOT NULL,
    automatic BOOLEAN NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    ended_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT pk_team_retrospectives PRIMARY KEY (id),
    CONSTRAINT uq_team_retrospectives_team_number UNIQUE (team_id, number),
    CONSTRAINT fk_team_retrospectives_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT ck_team_retrospectives_number_positive CHECK (number >= 1),
    CONSTRAINT ck_team_retrospectives_days_ordered
        CHECK (first_day >= 1 AND after_day >= first_day),
    CONSTRAINT ck_team_retrospectives_minutes_range CHECK (minutes BETWEEN 1 AND 120),
    CONSTRAINT ck_team_retrospectives_ended_after_started CHECK (ended_at >= started_at)
);

CREATE UNIQUE INDEX uq_team_retrospectives_open ON team_retrospectives (team_id) WHERE ended_at IS NULL;

CREATE TRIGGER team_retrospectives_team_version AFTER INSERT OR UPDATE ON team_retrospectives FOR EACH ROW EXECUTE FUNCTION bump_team_version();

GRANT SELECT ON team_retrospectives TO app_read;

GRANT INSERT ON team_retrospectives TO app_write;

GRANT UPDATE (ended_at) ON team_retrospectives TO app_write;

GRANT ALL PRIVILEGES ON team_retrospectives TO app_admin;

UPDATE alembic_version SET version_num='0020' WHERE alembic_version.version_num = '0019';

-- Running upgrade 0020 -> 0021

CREATE TABLE refused_actions (
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    team_id UUID NOT NULL,
    participant_id UUID,
    card_id UUID,
    day SMALLINT NOT NULL,
    action VARCHAR(9) NOT NULL,
    target VARCHAR(32),
    code VARCHAR(32) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    CONSTRAINT pk_refused_actions PRIMARY KEY (id),
    CONSTRAINT fk_refused_actions_team_id_teams FOREIGN KEY(team_id)
        REFERENCES teams (id) ON DELETE CASCADE,
    CONSTRAINT fk_refused_actions_participant_id_participants FOREIGN KEY(participant_id)
        REFERENCES participants (id) ON DELETE SET NULL,
    CONSTRAINT fk_refused_actions_card_id_cards FOREIGN KEY(card_id)
        REFERENCES cards (id) ON DELETE CASCADE,
    CONSTRAINT ck_refused_actions_day_non_negative CHECK (day >= 0),
    CONSTRAINT ck_refused_actions_action_valid
        CHECK (action IN ('roll', 'spend', 'move', 'refactor', 'close_day'))
);

CREATE INDEX ix_refused_actions_team_id ON refused_actions (team_id);

CREATE INDEX ix_refused_actions_participant_id ON refused_actions (participant_id);

CREATE INDEX ix_refused_actions_card_id ON refused_actions (card_id);

GRANT SELECT ON refused_actions TO app_read;

GRANT INSERT ON refused_actions TO app_write;

GRANT ALL PRIVILEGES ON refused_actions TO app_admin;

DROP TRIGGER game_sessions_live_notify ON game_sessions;

DROP TRIGGER teams_live_notify ON teams;

CREATE OR REPLACE FUNCTION notify_live_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    latest bigint;
BEGIN
    IF TG_TABLE_NAME = 'teams' THEN
        SELECT state_version INTO latest FROM teams WHERE id = NEW.id;
        IF FOUND THEN
            PERFORM pg_notify('agilesim_live', CAST(json_build_object(
                'scope', 'team', 'id', NEW.id, 'session_id', NEW.session_id,
                'version', latest) AS text));
        END IF;
    ELSE
        SELECT state_version INTO latest FROM game_sessions WHERE id = NEW.id;
        IF FOUND THEN
            PERFORM pg_notify('agilesim_live', CAST(json_build_object(
                'scope', 'session', 'id', NEW.id, 'session_id', NEW.id,
                'version', latest) AS text));
        END IF;
    END IF;
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER teams_live_notify AFTER UPDATE ON teams DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) EXECUTE FUNCTION notify_live_change();

CREATE CONSTRAINT TRIGGER game_sessions_live_notify AFTER UPDATE ON game_sessions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (OLD.state_version IS DISTINCT FROM NEW.state_version) EXECUTE FUNCTION notify_live_change();

DROP TRIGGER participants_session_version ON participants;

CREATE TRIGGER participants_session_version AFTER INSERT OR UPDATE OF session_id, team_id, display_name, role ON participants FOR EACH ROW EXECUTE FUNCTION bump_session_version();

CREATE TRIGGER participants_vote_team_version AFTER UPDATE OF captain_vote_id ON participants FOR EACH ROW WHEN (NEW.team_id IS NOT NULL AND OLD.captain_vote_id IS DISTINCT FROM NEW.captain_vote_id) EXECUTE FUNCTION bump_team_version();

UPDATE alembic_version SET version_num='0021' WHERE alembic_version.version_num = '0020';

-- Running upgrade 0021 -> 0022

ALTER TABLE game_events ADD COLUMN planned BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE game_events ADD COLUMN planned_day SMALLINT;

ALTER TABLE game_events ADD COLUMN for_all_teams BOOLEAN DEFAULT false NOT NULL;

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_planned_day_range CHECK (planned_day BETWEEN 1 AND 30);

ALTER TABLE game_events ADD CONSTRAINT ck_game_events_planned_day_of_planned CHECK (planned OR planned_day IS NULL);

ALTER TABLE game_event_teams ADD COLUMN skipped_reason VARCHAR(200);

ALTER TABLE game_event_teams ADD CONSTRAINT ck_game_event_teams_hit_or_skipped CHECK (day IS NULL OR skipped_reason IS NULL);

GRANT UPDATE (skipped_reason) ON game_event_teams TO app_write;

UPDATE alembic_version SET version_num='0022' WHERE alembic_version.version_num = '0021';

COMMIT;

