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
  current_day: number;
  wip_limits_enabled: boolean;
  lead_time_convention: LeadTimeConvention;
  cycle_time_definition: CycleTimeDefinition;
  started_at: string | null;
  finished_at: string | null;
  /** Advisory day timer (Q14): seconds left, 0 when up, null when off. */
  timer_seconds_left: number | null;
  /** Moves, rolls and spends wait (US-06). */
  paused: boolean;
}

export interface Team {
  id: string;
  session_id: string;
  name: string;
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
  squares_left: Record<string, number>;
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

export interface Board {
  team_id: string;
  day: number;
  wip_limits_enabled: boolean;
  cards: Card[];
  wip: WipCounter[];
  dice: Dice[];
  timer_seconds_left: number | null;
  paused: boolean;
  /** Today the technical-debt event is applied and the team may refactor (US-14). */
  refactoring_available: boolean;
  refactored_on_day: number | null;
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
}

/** What the facilitator should do now (US-32). */
export interface GameStep {
  code: "lobby" | "decide_event" | "switch_on_wip" | "play" | "close" | "finished";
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
}

export type EventStatus = "proposed" | "confirmed" | "applied" | "dismissed";

export interface GameEvent {
  id: string;
  day: number;
  title: string;
  description: string;
  source: "template" | "ai" | "manual";
  status: EventStatus;
  effect: string | null;
  effect_amount: number | null;
  applied_at: string | null;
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
  created_events: GameEvent[];
  model: string;
  input_tokens: number;
  output_tokens: number;
}

export interface EventProposal {
  event: GameEvent;
  reason: string;
  draft_id: string;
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
