/** Shapes of the JSON bodies of the AgileSim API (mirror of backend/agilesim/schemas). */

export type Role = "facilitator" | "participant";

export interface TokenResponse {
  access_token: string;
  token_type: string;
  role: string;
}

export interface Participant {
  id: string;
  session_id: string;
  team_id: string | null;
  display_name: string;
  role: "player" | "scrum_master";
}

export interface JoinResponse {
  access_token: string;
  token_type: string;
  rejoin_token: string;
  participant: Participant;
}

export type SessionStatus = "lobby" | "running" | "paused" | "finished";

/** "difference": Done day minus pull day (default); "inclusive": the pull day counts too. */
export type LeadTimeConvention = "difference" | "inclusive";
/** "active": without the days a card waited in a ready state (default); "elapsed": = Lead Time. */
export type CycleTimeDefinition = "active" | "elapsed";

export interface GameSession {
  id: string;
  name: string;
  join_code: string;
  status: SessionStatus;
  /**
   * Startup Flow: the highest day any team has reached. Every team plays at its own pace, so a
   * team's own day is `TeamState.current_day` or `Board.day`, never this.
   */
  current_day: number;
  /** Startup Flow: the days of the game, 1 to 30 (8 by default), chosen at creation. */
  total_days: number;
  wip_limits_enabled: boolean;
  lead_time_convention: LeadTimeConvention;
  cycle_time_definition: CycleTimeDefinition;
  started_at: string | null;
  finished_at: string | null;
  /**
   * Startup Flow: the advisory game timer (Q14): seconds left, 0 when up, null when off or when
   * it waits in the lobby for the start. LegoScrum: the timer of the current phase.
   */
  timer_seconds_left: number | null;
  /** Startup Flow: the length of the game timer the facilitator set (0-240), null when off. */
  timer_minutes: number | null;
  /** Startup Flow: a team's retrospective starts by itself after this day; null: only by hand. */
  retro_after_day?: number | null;
  /** Startup Flow: the length of a retrospective in minutes. */
  retro_minutes?: number;
  /** Moves, rolls and spends wait (US-06). */
  paused: boolean;
  /** Money lost when the emergency card is still open after the last day (US-13). */
  emergency_penalty: number;
  /** After refactoring a Development roll gives at most 6 (US-14). */
  dev_bonus_capped: boolean;
  /** The facilitator's own typed text may go to the AI service (US-23, opt-in). */
  ai_free_text: boolean;
  wip_switched_on_day: number | null;
  /** "scrum" for a LegoScrum session (US-26), "kanban" for Startup Flow. */
  kind: SessionKind;
  /** LegoScrum: sprints of the game (1 to 5, 3 in the scenario); null for Startup Flow. */
  sprint_count: number | null;
  /** LegoScrum: the sprint that runs, null in the lobby. */
  current_sprint: number | null;
  /** LegoScrum: the phase of the current sprint, null in the lobby and after the game. */
  sprint_phase: SprintPhase | null;
}

export type SessionKind = "kanban" | "scrum";
/** The game a new session plays: Startup Flow (Kanban, default) or LegoScrum (Scrum). */
export type SessionTemplate = "startup_flow" | "legoscrum";

/** Settings of a new session; every field has a default on the server. */
export interface SessionSettings {
  /** Days of the game, 1 to 30. */
  total_days: number;
  /** A team's retrospective starts by itself after this day; null: only by hand. */
  retro_after_day: number | null;
  retro_minutes: number;
  lead_time_convention: LeadTimeConvention;
  cycle_time_definition: CycleTimeDefinition;
  emergency_penalty: number;
  dev_bonus_capped: boolean;
  ai_free_text: boolean;
}

/** What a new LegoScrum session needs: the template and the number of sprints (US-26). */
export interface ScrumSettings {
  template: "legoscrum";
  sprint_count: number;
}

/** Changes whenever the page would show something new (live updates, US-04, US-21). */
export interface Version {
  version: string;
}

export interface Team {
  id: string;
  session_id: string;
  name: string;
}

/** A member of a team and the captain votes she has (Kanban). */
export interface CaptainVotes {
  participant_id: string;
  display_name: string;
  votes: number;
}

/**
 * A team as GET /sessions/{id}/teams sends it (Kanban): each team plays at its own pace and
 * its captain, chosen by a vote in the team or set by the facilitator, closes its day.
 */
export interface TeamState extends Team {
  /** The team's own day: 0 in the lobby. */
  current_day: number;
  /** The team has closed its last day. */
  finished: boolean;
  captain_id: string | null;
  captain_name: string | null;
  /** The facilitator set the captain; false: the vote decides. */
  captain_by_facilitator: boolean;
  /** Every member of the team with her votes. */
  votes: CaptainVotes[];
  /** The team is in its retrospective now and does not play. */
  in_retro?: boolean;
}

/** A retrospective of one team with the numbers of the days it looks back on (US-22). */
export interface Retro {
  id: string;
  team_id: string;
  team_name: string;
  /** 1 for the team's first retrospective. */
  number: number;
  first_day: number;
  after_day: number;
  minutes: number;
  /** It started by itself after the day set for the session. */
  automatic: boolean;
  started_at: string;
  ended_at: string | null;
  /** Advisory timer: 0 when up, null once the retrospective has ended. */
  seconds_left: number | null;
  done_cards: number;
  stuck_cards: number;
  money_earned: number;
  points_spent: number;
  roi: number | null;
}

export type WorkStage = "analysis" | "development" | "testing";
export type StageCode = "backlog" | WorkStage | "done";

export interface Card {
  id: string;
  number: number;
  title: string;
  value: number;
  is_emergency: boolean;
  stage: string;
  state: "in_progress" | "ready" | null;
  is_blocked: boolean;
  /** Points of its own stage that still unblock the card; null when it is not blocked. */
  unblock_points_left?: number | null;
  /** Work squares still to cross out, by work stage code. */
  squares_left: Record<string, number>;
  /** The card's work squares, by work stage code (same keys as `squares_left`). */
  squares_total: Record<string, number>;
  /**
   * The card entered its stage today (moved, pulled or put there by an event after the day
   * started): the team works on it at once, and it moves on tomorrow at the earliest.
   */
  entered_today: boolean;
  /**
   * No work is left in the card's stage: it stays in progress until the day closes, and is in
   * the stage's Done list, ready to move on, the next day.
   */
  finished_today?: boolean;
}

export interface WipCounter {
  stage: string;
  count: number;
  limit: number | null;
}

export interface Dice {
  stage: string;
  day: number;
  /** The face of the die. */
  value: number;
  /** Points the roll gives: +1 on Development after refactoring, 0 on the refactoring day. */
  points: number;
  points_left: number;
}

/** Whether the team's day can be closed now, and the unmet conditions as sentences. */
export interface CloseDay {
  allowed: boolean;
  reasons: string[];
}

export interface Board {
  team_id: string;
  /** The version of the board, like GET /teams/{id}/version: this board shows at least it. */
  version?: string;
  /** Published feedbacks of the team: they are loaded again when it grows. */
  feedback_count?: number;
  /** The team's own day. */
  day: number;
  /** Days of the game. */
  total_days: number;
  /** The team has closed its last day: the board is read-only. */
  finished: boolean;
  captain_id: string | null;
  captain_name: string | null;
  /** The caller is the team's captain (she closes the day). */
  is_captain: boolean;
  close_day: CloseDay;
  /** The retrospective the team is in now: until it ends the team cannot play. */
  retro?: Retro | null;
  wip_limits_enabled: boolean;
  cards: Card[];
  wip: WipCounter[];
  dice: Dice[];
  timer_seconds_left: number | null;
  paused: boolean;
  /** Today the technical-debt event is applied and the team may refactor (US-14). */
  refactoring_available: boolean;
  refactored_on_day: number | null;
  /** The emergency card is on the board: all dice go to it (US-13). */
  emergency_open: boolean;
  /** What today's applied events do to the dice, as sentences (own events with an effect). */
  rules_today: string[];
  /** Stages whose die cannot be rolled today because of an applied event. */
  no_roll_stages: string[];
  /** The calling player's captain vote (a participant id); null before a vote or for the facilitator. */
  my_vote_id: string | null;
}

export interface MoveResult {
  card: Card;
  replayed: boolean;
}

export interface SpendResult {
  card: Card;
  points_spent: number;
  squares_crossed: number;
  points_lost_to_rounding: number;
  points_left: number;
  replayed: boolean;
}

export interface TeamResult {
  team_id: string;
  team_name: string;
  done_cards: number;
  money_earned: number;
  avg_lead_time_days: number | null;
  avg_cycle_time_days: number | null;
  money_rank: number;
  points_spent: number;
  /** Money per dice point spent (US-20); null before any spend. */
  roi: number | null;
  /** The emergency card was still open after the last day (US-13). */
  emergency_unresolved: boolean;
  /** Money taken off for the unresolved emergency. */
  penalty: number;
}

export interface DashboardColumn {
  stage: string;
  count: number;
  /** The WIP limit when the limits are on. */
  limit: number | null;
}

/** One team on the facilitator's dashboard (US-21). */
export interface DashboardTeam {
  team_id: string;
  team_name: string;
  backlog_cards: number;
  columns: DashboardColumn[];
  blocked_cards: number;
  done_cards: number;
  money_earned: number;
  avg_lead_time_days: number | null;
}

/** What the facilitator should do now (US-32). */
export interface GameStep {
  /** lobby, paused, play, finished, …: the server's code of the step (used only as a style). */
  code: string;
  day: number;
  title: string;
  detail: string;
  help: string;
  close_allowed: boolean;
  help_opened: number;
}

/** The metrics of one team in one round (US-22). */
export interface RoundTeam {
  team_id: string;
  team_name: string;
  done_cards: number;
  money_earned: number;
  stuck_cards: number;
  points_spent: number;
  roi: number | null;
}

export interface GameRound {
  number: number;
  first_day: number;
  last_day: number;
  complete: boolean;
  teams: RoundTeam[];
}

export interface CardFlow {
  card_number: number;
  title: string;
  value: number;
  pulled_day: number | null;
  done_day: number | null;
  lead_time_days: number | null;
  cycle_time_days: number | null;
  /** The Cycle Time of the Kanban Guide: from the pull to Done, waiting included (US-19). */
  elapsed_days: number | null;
}

export type EventStatus = "proposed" | "confirmed" | "applied" | "dismissed";

export interface GameEvent {
  id: string;
  day: number;
  title: string;
  description: string;
  /** "ai": an own event whose fields came from the AI's proposal (event-effect). */
  source: "template" | "ai" | "manual";
  status: EventStatus;
  /** The scenario's effect, or the chosen one of an own event; null for old own events. */
  effect: string | null;
  /** The stage the effect concerns (block, skip a roll, change a roll). */
  effect_stage: string | null;
  /** Number of cards (block, pull). */
  effect_amount: number | null;
  /** Points that unblock a card, or the change of a roll. */
  effect_points: number | null;
  /** What the event does, as one plain sentence written by the server. */
  effect_text: string;
  applied_at: string | null;
  /** The teams the event hit (or will hit, when it is applied); empty for an older event. */
  team_ids: string[];
  /** The team day the event hit, by team id (applied events; each team has its own pace). */
  team_days: Record<string, number>;
  /** Created for later: it hits each team when the team's `planned_day` begins. */
  planned?: boolean;
  /** Null: the facilitator has not decided the day yet. */
  planned_day?: number | null;
  /** The teams a planned event will still hit. */
  waiting_team_ids?: string[];
  /** Why the event could not happen to a team on its day, by team id. */
  skipped_teams?: Record<string, string>;
}

/** The fields that keep an event for later instead of applying it now. */
export interface EventPlanFields {
  planned?: boolean;
  planned_day?: number | null;
}

/** An event card of the scenario that the facilitator can trigger on any day. */
export interface LibraryEvent {
  code: string;
  title: string;
  description: string;
  effect: string;
  stage: string | null;
  amount: number | null;
  points: number | null;
  /** What the event does, as one sentence. */
  effect_text: string;
}

/** Trigger a scenario event of the library for some teams (all teams still playing: omit). */
export interface LibraryEventTrigger extends EventPlanFields {
  library_code: string;
  team_ids?: string[];
}

/** Effects of an event of the facilitator's own; the server enforces them. */
export type CustomEffect = "none" | "block_top_card" | "skip_roll" | "roll_modifier" | "pull_cards";

/**
 * An own event for today (POST /sessions/{id}/events). The server checks the parameters per
 * effect, fills the defaults and drops the parameters the effect does not use.
 */
export interface EventCreate extends EventPlanFields {
  title: string;
  description: string;
  effect: CustomEffect;
  stage: WorkStage | null;
  /** Cards to block (1-3) or to pull (1-5). */
  amount: number | null;
  /** Points that unblock a card (1-6), or the change of a roll (-3 to +3, not 0). */
  points: number | null;
  /** The fields come from the AI's proposal: the event is stored with the source "ai". */
  from_ai: boolean;
  /** The teams the event hits; omitted: every team still playing. */
  team_ids?: string[];
}

// ---------------------------------------------------------------- cards of a session (Kanban)

/** Work squares of a card per work stage, 0 to 12 each. */
export interface CardWork {
  analysis: number;
  development: number;
  testing: number;
}

/** A card the facilitator writes or the AI proposes. */
export interface CardBody {
  title: string;
  value: number;
  work: CardWork;
}

/** A card of the session's own card list (GET /sessions/{id}/cards). */
export interface SessionCard extends CardBody {
  id: string;
  number: number;
  is_emergency: boolean;
  added_during_game: boolean;
}

/** A card added during the game goes to the boards of these teams (omitted: all). */
export interface CardCreate extends CardBody {
  team_ids?: string[];
  /** Backlog (default) or Analysis in progress (it then counts as entered today). */
  column?: "backlog" | "analysis";
}

/** Proposed cards, nothing saved: "template" when the AI is off or failed. */
export interface CardProposals {
  cards: CardBody[];
  source: "ai" | "template";
  /** Why the template set is offered (source "template"). */
  fallback_reason: string | null;
  /** AI cards left out because they broke the card rules. */
  dropped: number;
  model: string;
}

// ---------------------------------------------------------------- AI assistant

export interface AssistantStatus {
  enabled: boolean;
  chat_model: string | null;
  fast_model: string | null;
  tools: string[];
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ToolUse {
  name: string;
  arguments: Record<string, unknown>;
  is_error: boolean;
}

export interface ChatReply {
  reply: string;
  tools_used: ToolUse[];
  /** Always empty: the assistant no longer creates events (Q22). */
  created_events: GameEvent[];
  model: string;
  input_tokens: number;
  output_tokens: number;
}

export interface AffectedCards {
  team_id: string;
  team_name: string;
  cards: number[];
}

/**
 * The AI's proposal of one event for the chosen teams (US-24): a scenario event of the library
 * or an own event with an effect. Nothing changes until the facilitator triggers it
 * (POST /sessions/{id}/events) and records her decision with the draft review.
 */
export interface EventProposal {
  kind: "library" | "own";
  /** The library event's code (kind "library"). */
  library_code: string | null;
  title: string;
  description: string;
  effect: string;
  /** Own event: the stage the effect concerns. */
  stage: WorkStage | null;
  /** Own event: number of cards (block, pull). */
  amount: number | null;
  /** Own event: points to unblock, or the change of a roll. */
  points: number | null;
  /** What the event will do, as the server enforces it. */
  effect_text: string;
  /** The teams the event would hit. */
  team_ids: string[];
  /** What triggering the event would do now, per team. */
  affected: AffectedCards[];
  reason: string;
  draft_id: string;
  model: string;
}

/** The AI's effect for the facilitator's own event text; nothing is created (a proposal). */
export interface EventEffectProposal {
  title: string;
  description: string;
  effect: CustomEffect;
  stage: WorkStage | null;
  amount: number | null;
  points: number | null;
  /** What the event will do, as the server enforces it. */
  effect_text: string;
  reason: string;
  model: string;
}

export interface RetroContent {
  summary: string;
  went_well: string[];
  to_improve: string[];
  experiments: string[];
}

export interface RetroDraft {
  draft_id: string;
  team_id: string;
  team_name: string;
  content: RetroContent;
  verified: boolean;
  unverified_numbers: number[];
  model: string;
  /** template: the AI did not answer in time, failed or wrote wrong numbers (US-23). */
  source: "ai" | "template";
  fallback_reason: string | null;
}

/** Approve (with the facilitator's edits) or reject a draft. */
export interface DraftReview {
  approve: boolean;
  /** The retrospective text as the facilitator edited it. */
  content?: RetroContent;
  /** The event wording as the facilitator edited it. */
  title?: string;
  description?: string;
}

/** Approved retrospective feedback, as the team sees it (US-23); a team's list is newest first. */
export interface TeamFeedback {
  draft_id: string;
  content: RetroContent;
  approved_at: string | null;
  /** 1 = the team's first approved feedback, by approval time. */
  number: number;
  /** The team's day when the draft was made; null for drafts from before migration 0018. */
  team_day: number | null;
  created_at: string;
}

/** The published feedback of one team (GET /sessions/{id}/feedback, for the facilitator). */
export interface SessionFeedback {
  team_id: string;
  team_name: string;
  items: TeamFeedback[];
}

export type DraftStatus = "draft" | "approved" | "rejected";

export interface AiDraft {
  id: string;
  kind: "event" | "retro_feedback";
  team_id: string | null;
  content: string;
  model: string;
  status: DraftStatus;
  created_at: string;
  reviewed_at: string | null;
}

// ---------------------------------------------------------------- survey (US-25)

export type SurveyPhase = "pre" | "post";

export interface MySurvey {
  pre: number | null;
  post: number | null;
  /** The question the player can answer now, null when there is none. */
  open_phase: SurveyPhase | null;
}

export interface SurveyRow {
  display_name: string;
  pre: number | null;
  post: number | null;
}

export interface SurveyResults {
  answers: SurveyRow[];
  /** Players who answered before and after. */
  paired: number;
  mean_pre: number | null;
  mean_post: number | null;
}

// ---------------------------------------------------------------- administration (US-28)

export interface Me {
  id: string;
  display_name: string;
  email: string;
  is_admin: boolean;
}

export interface FacilitatorAdmin {
  id: string;
  display_name: string;
  email: string;
  is_active: boolean;
  is_admin: boolean;
  created_at: string;
  sessions: number;
}

export interface SessionAdmin {
  id: string;
  name: string;
  join_code: string;
  status: SessionStatus;
  facilitator_name: string;
  participants: number;
  created_at: string;
}

export interface ParticipantAdmin {
  id: string;
  display_name: string;
  team_name: string | null;
  survey_answers: number;
}

export interface TemplateSummary {
  code: string;
  name: string;
  kind: "kanban" | "scrum";
  /** The latest version: new sessions start from it. */
  version: number;
  cards: number;
  events: number;
  /** Sessions of every version of the template. */
  sessions: number;
}

export interface TemplateCard {
  number: number;
  title: string;
  value: number;
  is_emergency: boolean;
  start_stage: string | null;
  /** Work squares by stage code. */
  work: Record<string, number>;
}

export interface TemplateEvent {
  code: string;
  day: number;
  title: string;
  description: string;
  effect: string;
}

export interface Template {
  code: string;
  name: string;
  kind: "kanban" | "scrum";
  version: number;
  stages: string[];
  cards: TemplateCard[];
  events: TemplateEvent[];
}

export interface TemplateEdit {
  version: number;
  name?: string;
  cards?: { number: number; title: string; value: number }[];
  events?: { code: string; title: string; description: string }[];
}

// ---------------------------------------------------------------- LegoScrum (US-26, US-29-31)

export type SprintPhase = "planning" | "sprinting" | "review" | "retrospective";

/** An item of the shared product backlog, in priority order (lower is more important). */
export interface BacklogItem {
  id: string;
  title: string;
  /** Estimate, 1 to 12 story points. */
  story_points: number;
  priority: number;
  /** open: in the product backlog; planned: in a team's current sprint; accepted: done. */
  status: "open" | "planned" | "accepted";
  team_id: string | null;
  sprint: number | null;
}

export type SprintItemStatus = "planned" | "accepted" | "rejected";

/** An item a team took into a sprint, with the review result. */
export interface SprintItem {
  id: string;
  item_id: string;
  title: string;
  story_points: number;
  sprint: number;
  status: SprintItemStatus;
  note: string | null;
}

/** One sprint of one team (US-30): velocity = story points of the accepted items. */
export interface Velocity {
  sprint: number;
  planned_points: number;
  accepted_points: number;
  accepted_items: number;
  /** Review notes, for the retrospective (UC-03 4a). */
  notes: string[];
}

export interface ScrumTeam {
  team_id: string;
  team_name: string;
  /** Players in the team; the scenario asks for 4 to 6. */
  members?: number;
  /** Items the team commits to in a sprint (US-29); null until the facilitator sets it. */
  capacity: number | null;
  /** The team's own whiteboard; null: the session's board_url is used. */
  board_url: string | null;
  /** The team's items of the current sprint. */
  items: SprintItem[];
  velocities: Velocity[];
}

/** Everything a LegoScrum page shows (GET /sessions/{id}/scrum). */
export interface ScrumState {
  sprint_count: number;
  current_sprint: number | null;
  phase: SprintPhase | null;
  /** Length of the current phase in the scenario. */
  phase_minutes: number | null;
  timer_seconds_left: number | null;
  paused: boolean;
  status: string;
  /** The shared whiteboard (Q9): the fallback for teams without their own link. */
  board_url: string | null;
  backlog: BacklogItem[];
  teams: ScrumTeam[];
}
