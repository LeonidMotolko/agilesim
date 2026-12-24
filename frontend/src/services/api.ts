import type {
  AiDraft,
  AssistantStatus,
  Board,
  Card,
  CardBody,
  CardCreate,
  CardFlow,
  CardProposals,
  ChatMessage,
  ChatReply,
  DashboardTeam,
  Dice,
  DraftReview,
  EventCreate,
  EventEffectProposal,
  EventProposal,
  FacilitatorAdmin,
  GameEvent,
  GameRound,
  GameSession,
  GameStep,
  JoinResponse,
  LibraryEvent,
  LibraryEventTrigger,
  Me,
  MoveResult,
  MySurvey,
  Participant,
  ParticipantAdmin,
  Retro,
  RetroDraft,
  ScrumSettings,
  ScrumState,
  SessionAdmin,
  SessionCard,
  SessionFeedback,
  SessionSettings,
  SpendResult,
  StageCode,
  SurveyPhase,
  SurveyResults,
  Team,
  TeamFeedback,
  TeamState,
  TeamResult,
  Template,
  TemplateEdit,
  TemplateSummary,
  TokenResponse,
  Version,
  WorkStage,
} from "../types/api";
import { download, openStream, request } from "./http";

const get = <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, { signal });
const post = <T>(path: string, body?: unknown, auth = true) =>
  request<T>("POST", path, { body, auth });
const put = <T>(path: string, body: unknown) => request<T>("PUT", path, { body });
const remove = (path: string) => request<null>("DELETE", path);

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
  /** The signed-in facilitator, with whether she may open the administration (US-28). */
  authMe: (signal?: AbortSignal) => get<Me>("/auth/me", signal),

  listSessions: (signal?: AbortSignal) => get<GameSession[]>("/sessions", signal),
  /** A Startup Flow session with its settings, or a LegoScrum session with its sprints. */
  createSession: (name: string, settings: SessionSettings | ScrumSettings) =>
    post<GameSession>("/sessions", { name, ...settings }),
  getSession: (id: string, signal?: AbortSignal) => get<GameSession>(`/sessions/${id}`, signal),
  /** The AI opt-in and the retrospective (any time) or the number of days (lobby only). */
  updateSettings: (
    sessionId: string,
    settings: {
      ai_free_text?: boolean;
      total_days?: number;
      /** null: retrospectives start only by hand. */
      retro_after_day?: number | null;
      retro_minutes?: number;
    },
  ) => request<GameSession>("PATCH", `/sessions/${sessionId}/settings`, { body: settings }),
  /** Changes with every change of the session or its boards: poll it, reload on change. */
  sessionVersion: (sessionId: string, signal?: AbortSignal) =>
    get<Version>(`/sessions/${sessionId}/version`, signal),
  /**
   * The live stream of the session (Server-Sent Events): "ready", then a "change" for every
   * change the caller may see. The pages read it through useVersion.
   */
  sessionLive: (sessionId: string, signal: AbortSignal) =>
    openStream(`/sessions/${sessionId}/live`, signal),
  /** US-21: all teams at a glance. */
  dashboard: (sessionId: string, signal?: AbortSignal) =>
    get<DashboardTeam[]>(`/sessions/${sessionId}/dashboard`, signal),
  /** Each team's day, finished state, captain and votes (Kanban); players may read it too. */
  listTeams: (sessionId: string, signal?: AbortSignal) =>
    get<TeamState[]>(`/sessions/${sessionId}/teams`, signal),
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
  /**
   * Startup Flow: the advisory game timer (Q14), 1 to 240 minutes for the whole game; 0 stops
   * it. Set in the lobby it starts with the game. LegoScrum: restarts the phase timer.
   */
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
  /** Ends the game for every team now (the facilitator). */
  finishSession: (sessionId: string) => post<GameSession>(`/sessions/${sessionId}/finish`),
  /**
   * Closes one team's day: the captain, or the facilitator. `expectedDay` is the day the caller
   * sees (409 when it was closed meanwhile); `force` (facilitator only) skips the conditions
   * "every die rolled" and "a point spent today", which otherwise refuse with 422.
   */
  closeTeamDay: (teamId: string, expectedDay: number, force = false) =>
    post<Board>(`/teams/${teamId}/next-day`, { expected_day: expectedDay, force }),
  /** A player votes for a member of her own team as captain; voting again changes the vote. */
  captainVote: (teamId: string, participantId: string) =>
    post<TeamState>(`/teams/${teamId}/captain-vote`, { participant_id: participantId }),
  /** The facilitator sets the captain (a participant), or hands the choice back to the vote (null). */
  setCaptain: (sessionId: string, teamId: string, participantId: string | null) =>
    put<TeamState>(`/sessions/${sessionId}/teams/${teamId}/captain`, {
      participant_id: participantId,
    }),
  /** The limits can be switched on and off on any day. */
  setWipLimits: (sessionId: string, enabled: boolean) =>
    post<GameSession>(`/sessions/${sessionId}/wip-limits`, { enabled }),
  results: (sessionId: string, signal?: AbortSignal) =>
    get<TeamResult[]>(`/sessions/${sessionId}/results`, signal),
  step: (sessionId: string, signal?: AbortSignal) =>
    get<GameStep>(`/sessions/${sessionId}/step`, signal),
  openHelp: (sessionId: string) => post<{ help_opened: number }>(`/sessions/${sessionId}/help`),
  rounds: (sessionId: string, signal?: AbortSignal) =>
    get<GameRound[]>(`/sessions/${sessionId}/rounds`, signal),
  /** Every retrospective of the session with its numbers, the newest of each team first. */
  sessionRetros: (sessionId: string, signal?: AbortSignal) =>
    get<Retro[]>(`/sessions/${sessionId}/retrospectives`, signal),
  /** Stops one team for its retrospective now; the other teams play on. */
  startRetro: (teamId: string, minutes: number) =>
    post<Retro>(`/teams/${teamId}/retrospective`, { minutes }),
  endRetro: (teamId: string) => post<Retro>(`/teams/${teamId}/retrospective/end`),
  /** The log of the session: XLSX with a sheet per team, or CSV with every move (US-18). */
  exportLog: (sessionId: string, kind: "xlsx" | "csv") =>
    download(`/sessions/${sessionId}/export.${kind}`, `agilesim-log.${kind}`),
  /** The actions the rules refused, with the reason (UC-02 4a). */
  exportRefused: (sessionId: string) =>
    download(`/sessions/${sessionId}/refused.csv`, "agilesim-refused.csv"),

  /** US-25: the confidence question of the player before and after the game. */
  mySurvey: (signal?: AbortSignal) => get<MySurvey>("/participants/me/survey", signal),
  answerSurvey: (phase: SurveyPhase, confidence: number) =>
    post<MySurvey>("/participants/me/survey", { phase, confidence }),
  surveyResults: (sessionId: string, signal?: AbortSignal) =>
    get<SurveyResults>(`/sessions/${sessionId}/survey`, signal),
  exportSurvey: (sessionId: string) =>
    download(`/sessions/${sessionId}/survey.csv`, "agilesim-survey.csv"),

  listEvents: (sessionId: string, signal?: AbortSignal) =>
    get<GameEvent[]>(`/sessions/${sessionId}/events`, signal),
  /** The scenario's event cards, which the facilitator can trigger on any day. */
  eventLibrary: (sessionId: string, signal?: AbortSignal) =>
    get<LibraryEvent[]>(`/sessions/${sessionId}/events/library`, signal),
  /**
   * An event that applies at once to each chosen team's current day: a library event
   * (`library_code`) or an own event with an effect the server enforces (422 names a wrong
   * parameter). Without `team_ids` it hits every team still playing.
   */
  createEvent: (sessionId: string, body: EventCreate | LibraryEventTrigger) =>
    post<GameEvent>(`/sessions/${sessionId}/events`, body),
  /** Set, change or clear (null) the day of a planned event. */
  planEvent: (sessionId: string, eventId: string, plannedDay: number | null) =>
    put<GameEvent>(`/sessions/${sessionId}/events/${eventId}/plan`, { planned_day: plannedDay }),
  applyEvent: (sessionId: string, eventId: string) =>
    post<GameEvent>(`/sessions/${sessionId}/events/${eventId}/apply`),
  dismissEvent: (sessionId: string, eventId: string) =>
    post<GameEvent>(`/sessions/${sessionId}/events/${eventId}/dismiss`),

  /** The session's own card list (Startup Flow): 409 for a session made before card editing. */
  listCards: (sessionId: string, signal?: AbortSignal) =>
    get<SessionCard[]>(`/sessions/${sessionId}/cards`, signal),
  /**
   * In the lobby: a card for the backlog list. While the game runs: also on the boards of
   * `team_ids` (all teams when omitted), in the backlog or in Analysis.
   */
  addCard: (sessionId: string, body: CardCreate) =>
    post<SessionCard>(`/sessions/${sessionId}/cards`, body),
  /** Several cards at once (the accepted AI proposals), lobby only, at most 50. */
  addCards: (sessionId: string, cards: CardBody[]) =>
    post<SessionCard[]>(`/sessions/${sessionId}/cards/bulk`, { cards }),
  /** Lobby only (409 otherwise). */
  updateCard: (sessionId: string, cardId: string, body: CardBody) =>
    put<SessionCard>(`/sessions/${sessionId}/cards/${cardId}`, body),
  /** Lobby only (409 otherwise). */
  deleteAllCards: (sessionId: string) => remove(`/sessions/${sessionId}/cards`),
  deleteCard: (sessionId: string, cardId: string) =>
    remove(`/sessions/${sessionId}/cards/${cardId}`),

  board: (teamId: string, signal?: AbortSignal) => get<Board>(`/teams/${teamId}/board`, signal),
  teamVersion: (teamId: string, signal?: AbortSignal) =>
    get<Version>(`/teams/${teamId}/version`, signal),
  /** US-23: the retrospective feedback the facilitator approved for the team. */
  teamFeedback: (teamId: string, signal?: AbortSignal) =>
    get<TeamFeedback[]>(`/teams/${teamId}/feedback`, signal),
  /** The published feedback of every team, for the facilitator's history. */
  sessionFeedback: (sessionId: string, signal?: AbortSignal) =>
    get<SessionFeedback[]>(`/sessions/${sessionId}/feedback`, signal),
  flow: (teamId: string, signal?: AbortSignal) => get<CardFlow[]>(`/teams/${teamId}/flow`, signal),
  rollDie: (teamId: string, stage: WorkStage) => post<Dice>(`/teams/${teamId}/dice`, { stage }),
  /** US-14: the whole Development roll of today goes to refactoring; later rolls +1. */
  refactor: (teamId: string) => post<Dice>(`/teams/${teamId}/refactor`),
  /** US-08/US-09: points go to cards of their own stage; `help` gives them to another stage. */
  spend: (
    teamId: string,
    body: {
      card_id: string;
      source_stage: WorkStage;
      points: number;
      request_id: string;
      help: boolean;
    },
  ) => post<SpendResult>(`/teams/${teamId}/spend`, body),
  moveCard: (teamId: string, cardId: string, body: { to_stage: StageCode; request_id: string }) =>
    post<MoveResult>(`/teams/${teamId}/cards/${cardId}/move`, body),

  assistantStatus: (signal?: AbortSignal) => get<AssistantStatus>("/assistant/status", signal),
  assistantChat: (sessionId: string, body: { message: string; history: ChatMessage[] }) =>
    post<ChatReply>(`/sessions/${sessionId}/assistant/chat`, body),
  /**
   * US-24: the AI proposes one library or own event for the teams (all still playing when
   * omitted); nothing changes until the facilitator triggers it with `createEvent`.
   */
  proposeEvent: (sessionId: string, hint: string, teamIds?: string[]) =>
    post<EventProposal>(
      `/sessions/${sessionId}/assistant/event-proposal`,
      teamIds === undefined ? { hint } : { hint, team_ids: teamIds },
    ),
  /** The AI turns the facilitator's event text into an allowed effect (needs the opt-in). */
  eventEffect: (sessionId: string, text: string) =>
    post<EventEffectProposal>(`/sessions/${sessionId}/assistant/event-effect`, { text }),
  /** Proposed cards from the facilitator's instruction; nothing is saved (template without AI). */
  proposeCards: (sessionId: string, instruction: string, count: number) =>
    post<CardProposals>(`/sessions/${sessionId}/assistant/cards`, { instruction, count }),
  retroDraft: (sessionId: string, teamId: string) =>
    post<RetroDraft>(`/sessions/${sessionId}/assistant/retro`, { team_id: teamId }),
  reviewDraft: (sessionId: string, draftId: string, review: DraftReview) =>
    post<AiDraft>(`/sessions/${sessionId}/assistant/drafts/${draftId}/review`, review),

  /** LegoScrum (US-26, US-29-31): sprint, phase, timer, backlogs and velocities. */
  scrumState: (sessionId: string, signal?: AbortSignal) =>
    get<ScrumState>(`/sessions/${sessionId}/scrum`, signal),
  addBacklogItem: (sessionId: string, body: { title: string; story_points: number }) =>
    post<ScrumState>(`/sessions/${sessionId}/scrum/backlog`, body),
  /** A new title, estimate or priority (lower is more important). */
  updateBacklogItem: (
    sessionId: string,
    itemId: string,
    body: { title?: string; story_points?: number; priority?: number },
  ) => request<ScrumState>("PATCH", `/sessions/${sessionId}/scrum/backlog/${itemId}`, { body }),
  /** Only an item that was never in a sprint. */
  deleteBacklogItem: (sessionId: string, itemId: string) =>
    remove(`/sessions/${sessionId}/scrum/backlog/${itemId}`),
  /** The shared whiteboard link (Q9), the fallback for teams without their own: https only. */
  setBoardUrl: (sessionId: string, boardUrl: string | null) =>
    request<ScrumState>("PUT", `/sessions/${sessionId}/scrum/board-url`, {
      body: { board_url: boardUrl },
    }),
  /** A team's own whiteboard link: https only; null removes it (the shared link is used). */
  setTeamBoardUrl: (teamId: string, boardUrl: string | null) =>
    request<ScrumState>("PUT", `/teams/${teamId}/board-url`, { body: { board_url: boardUrl } }),
  /** US-29: how many items the team commits to in a sprint. */
  setCapacity: (teamId: string, capacity: number) =>
    request<null>("PUT", `/teams/${teamId}/capacity`, { body: { capacity } }),
  startScrum: (sessionId: string) => post<GameSession>(`/sessions/${sessionId}/scrum/start`),
  /** Planning: refused with "Capacity N reached" when the team's sprint is full (US-29). */
  planItem: (teamId: string, itemId: string) =>
    post<null>(`/teams/${teamId}/sprint-items`, { item_id: itemId }),
  unplanItem: (teamId: string, itemId: string) => remove(`/teams/${teamId}/sprint-items/${itemId}`),
  /** The Product Owner accepts or rejects an item at the review (UC-03 step 4). */
  reviewItem: (sessionId: string, sprintItemId: string, accepted: boolean, note: string | null) =>
    post<null>(`/sessions/${sessionId}/scrum/review/${sprintItemId}`, { accepted, note }),
  /** Planning, sprinting, review, retrospective, then the next sprint or the end (US-31). */
  nextPhase: (sessionId: string) => post<GameSession>(`/sessions/${sessionId}/scrum/next-phase`),

  /** US-28: administration, for the facilitators named in AGILESIM_ADMIN_EMAILS. */
  adminFacilitators: (signal?: AbortSignal) =>
    get<FacilitatorAdmin[]>("/admin/facilitators", signal),
  setFacilitatorActive: (facilitatorId: string, active: boolean) =>
    request<FacilitatorAdmin>("PUT", `/admin/facilitators/${facilitatorId}/active`, {
      body: { active },
    }),
  adminSessions: (signal?: AbortSignal) => get<SessionAdmin[]>("/admin/sessions", signal),
  adminParticipants: (sessionId: string, signal?: AbortSignal) =>
    get<ParticipantAdmin[]>(`/admin/sessions/${sessionId}/participants`, signal),
  deleteParticipant: (participantId: string) => remove(`/admin/participants/${participantId}`),
  deleteSession: (sessionId: string) => remove(`/admin/sessions/${sessionId}`),
  adminTemplates: (signal?: AbortSignal) => get<TemplateSummary[]>("/admin/templates", signal),
  adminTemplate: (code: string, signal?: AbortSignal) =>
    get<Template>(`/admin/templates/${encodeURIComponent(code)}`, signal),
  /** Saves the edits as the next version; existing sessions keep the version they began with. */
  editTemplate: (code: string, edit: TemplateEdit) =>
    request<Template>("PUT", `/admin/templates/${encodeURIComponent(code)}`, { body: edit }),
};
