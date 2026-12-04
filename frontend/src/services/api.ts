import type {
  AiDraft,
  AssistantStatus,
  Board,
  Card,
  ChatMessage,
  ChatReply,
  Dice,
  EventProposal,
  RetroDraft,
  CardFlow,
  CycleTimeDefinition,
  GameEvent,
  GameRound,
  GameStep,
  GameSession,
  JoinResponse,
  LeadTimeConvention,
  MoveResult,
  Participant,
  SpendResult,
  Team,
  TeamResult,
  TokenResponse,
  WorkStage,
  StageCode,
} from "../types/api";
import { download, request } from "./http";

const get = <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, { signal });
const post = <T>(path: string, body?: unknown, auth = true) =>
  request<T>("POST", path, { body, auth });

export interface Credentials {
  email: string;
  password: string;
}

export interface Registration extends Credentials {
  display_name: string;
}

/** One typed function per endpoint of the backend (see docs/frontend.md). */
export const api = {
  register: (body: Registration) => post<TokenResponse>("/auth/register", body, false),
  login: (body: Credentials) => post<TokenResponse>("/auth/login", body, false),

  listSessions: (signal?: AbortSignal) => get<GameSession[]>("/sessions", signal),
  createSession: (
    name: string,
    conventions: {
      lead_time_convention: LeadTimeConvention;
      cycle_time_definition: CycleTimeDefinition;
    },
  ) => post<GameSession>("/sessions", { name, ...conventions }),
  getSession: (id: string, signal?: AbortSignal) => get<GameSession>(`/sessions/${id}`, signal),
  listTeams: (sessionId: string, signal?: AbortSignal) =>
    get<Team[]>(`/sessions/${sessionId}/teams`, signal),
  listParticipants: (sessionId: string, signal?: AbortSignal) =>
    get<Participant[]>(`/sessions/${sessionId}/participants`, signal),
  /** US-03: the facilitator puts a participant into a team (null: no team). */
  assignTeam: (sessionId: string, participantId: string, teamId: string | null) =>
    request<Participant>("PUT", `/sessions/${sessionId}/participants/${participantId}/team`, {
      body: { team_id: teamId },
    }),
  /** US-06: players can look but not act while the game is paused. */
  pause: (sessionId: string, paused: boolean) =>
    post<GameSession>(`/sessions/${sessionId}/pause`, { paused }),
  /** US-06: the facilitator puts a card into any column; logged as manual with the comment. */
  correctCard: (
    teamId: string,
    cardId: string,
    body: { to_stage: StageCode; to_state: "in_progress" | "ready" | null; comment: string },
  ) => post<Card>(`/teams/${teamId}/cards/${cardId}/correct`, body),
  /** The advisory day timer (Q14); 0 minutes stops it. */
  setTimer: (sessionId: string, minutes: number) =>
    post<GameSession>(`/sessions/${sessionId}/timer`, { minutes }),
  me: (signal?: AbortSignal) => get<Participant>("/participants/me", signal),
  createTeam: (sessionId: string, name: string) =>
    post<Team>(`/sessions/${sessionId}/teams`, { name }),

  teamsByJoinCode: (code: string, signal?: AbortSignal) =>
    get<Team[]>(`/join/${encodeURIComponent(code)}/teams`, signal),
  join: (body: {
    join_code: string;
    display_name: string;
    team_id: string | null;
    consent: boolean;
  }) => post<JoinResponse>("/join", body, false),
  rejoin: (rejoinToken: string) =>
    post<JoinResponse>("/rejoin", { rejoin_token: rejoinToken }, false),

  startGame: (sessionId: string) => post<GameSession>(`/sessions/${sessionId}/start`),
  nextDay: (sessionId: string, skipEvents = false) =>
    post<GameSession>(`/sessions/${sessionId}/next-day`, { skip_events: skipEvents }),
  setWipLimits: (sessionId: string, enabled: boolean) =>
    post<GameSession>(`/sessions/${sessionId}/wip-limits`, { enabled }),
  results: (sessionId: string, signal?: AbortSignal) =>
    get<TeamResult[]>(`/sessions/${sessionId}/results`, signal),
  step: (sessionId: string, signal?: AbortSignal) =>
    get<GameStep>(`/sessions/${sessionId}/step`, signal),
  openHelp: (sessionId: string) => post<{ help_opened: number }>(`/sessions/${sessionId}/help`),
  rounds: (sessionId: string, signal?: AbortSignal) =>
    get<GameRound[]>(`/sessions/${sessionId}/rounds`, signal),
  /** The log of the session: XLSX with a sheet per team, or CSV with every move (US-18). */
  exportLog: (sessionId: string, kind: "xlsx" | "csv") =>
    download(`/sessions/${sessionId}/export.${kind}`, `agilesim-log.${kind}`),

  listEvents: (sessionId: string, signal?: AbortSignal) =>
    get<GameEvent[]>(`/sessions/${sessionId}/events`, signal),
  createEvent: (sessionId: string, body: { title: string; description: string }) =>
    post<GameEvent>(`/sessions/${sessionId}/events`, body),
  applyEvent: (sessionId: string, eventId: string) =>
    post<GameEvent>(`/sessions/${sessionId}/events/${eventId}/apply`),
  dismissEvent: (sessionId: string, eventId: string) =>
    post<GameEvent>(`/sessions/${sessionId}/events/${eventId}/dismiss`),

  board: (teamId: string, signal?: AbortSignal) => get<Board>(`/teams/${teamId}/board`, signal),
  flow: (teamId: string, signal?: AbortSignal) => get<CardFlow[]>(`/teams/${teamId}/flow`, signal),
  rollDie: (teamId: string, stage: WorkStage) => post<Dice>(`/teams/${teamId}/dice`, { stage }),
  /** US-14: the whole Development roll of today goes to refactoring; later rolls +1. */
  refactor: (teamId: string) => post<Dice>(`/teams/${teamId}/refactor`),
  spend: (
    teamId: string,
    body: { card_id: string; source_stage: WorkStage; points: number; request_id: string },
  ) => post<SpendResult>(`/teams/${teamId}/spend`, body),
  moveCard: (teamId: string, cardId: string, body: { to_stage: StageCode; request_id: string }) =>
    post<MoveResult>(`/teams/${teamId}/cards/${cardId}/move`, body),

  assistantStatus: (signal?: AbortSignal) => get<AssistantStatus>("/assistant/status", signal),
  assistantChat: (sessionId: string, body: { message: string; history: ChatMessage[] }) =>
    post<ChatReply>(`/sessions/${sessionId}/assistant/chat`, body),
  proposeEvent: (sessionId: string, hint: string) =>
    post<EventProposal>(`/sessions/${sessionId}/assistant/event-proposal`, { hint }),
  retroDraft: (sessionId: string, teamId: string) =>
    post<RetroDraft>(`/sessions/${sessionId}/assistant/retro`, { team_id: teamId }),
  reviewDraft: (sessionId: string, draftId: string, approve: boolean) =>
    post<AiDraft>(`/sessions/${sessionId}/assistant/drafts/${draftId}/review`, { approve }),
};
