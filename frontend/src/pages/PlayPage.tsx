import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";

import { BoardView, canTakePoints, waitText } from "../components/BoardView";
import { DayStrip } from "../components/DayStrip";
import { DieTray } from "../components/Dice";
import { ErrorBanner } from "../components/ErrorBanner";
import { FeedbackBlocks } from "../components/FeedbackList";
import { GameTimer } from "../components/GameTimer";
import { LiveIndicator } from "../components/LiveIndicator";
import { LoadingState } from "../components/LoadingState";
import {
  SectionLayout,
  useSection,
  type SectionBadge,
  type SectionItem,
} from "../components/SectionLayout";
import { TeamRetro } from "../components/TeamRetro";
import { useToast } from "../components/Toasts";
import {
  HELP_MIN_POINTS,
  LIVE_DATA_POLL_MS,
  POLL_MS,
  SAFETY_POLL_MS,
  SPEND_MAX,
  VERSION_POLL_MS,
  WORK_STAGES,
  stageLabel,
} from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { useVersion } from "../hooks/useVersion";
import { api } from "../services/api";
import { useAuth } from "../state/AuthContext";
import type {
  Board,
  Card,
  Dice,
  GameEvent,
  GameSession,
  MySurvey,
  SpendResult,
  StageCode,
  TeamFeedback,
  TeamState,
  WorkStage,
} from "../types/api";
import { describeError, newRequestId } from "../utils/errors";
import { prefersReducedMotion } from "../utils/motion";
import { hasTeamPart, sessionPart, teamPart, versionAfterChange } from "../utils/versions";
import { ScrumPlay } from "./ScrumPlay";

export function PlayPage() {
  const { auth } = useAuth();
  const participant = auth?.participant ?? null;
  if (participant === null) {
    return (
      <p className="banner banner-error" role="alert">
        You are not in a game yet. Join a game first.
      </p>
    );
  }
  if (participant.team_id === null) {
    return (
      <WaitingForTeam playerName={participant.display_name} sessionId={participant.session_id} />
    );
  }
  return (
    <GamePlay
      key={participant.team_id}
      teamId={participant.team_id}
      sessionId={participant.session_id}
      participantId={participant.id}
      playerName={participant.display_name}
      rejoinToken={auth?.rejoinToken ?? null}
    />
  );
}

/**
 * Which game the player is in: a LegoScrum session (US-26) has a sprint page, a Startup Flow
 * session the Kanban board. When the session cannot be read the board page decides (M1: a 403
 * there reads the player again).
 */
function GamePlay(props: TeamPlayProps) {
  const { sessionId } = props;
  const loadSession = useCallback(
    (signal: AbortSignal) => api.getSession(sessionId, signal),
    [sessionId],
  );
  const session = useAsync(loadSession);
  if (session.data === null && session.error === null) {
    return <LoadingState label="Loading your game…" />;
  }
  if (session.data?.kind === "scrum") {
    return (
      <ScrumPlay
        {...props}
        survey={(key) => <SurveyCard refreshKey={key} topic={surveyTopic("scrum")} empty />}
      />
    );
  }
  return <TeamPlay {...props} />;
}

/**
 * What the confidence question asks about. The server stores only the phase and the answer,
 * paired per participant, so the "pre" and the "post" question of a session must name the same
 * method: the one of the session's game.
 */
export function surveyTopic(kind: GameSession["kind"]): string {
  return kind === "scrum" ? "Scrum" : "Kanban";
}

/** A player who joined without a team waits here until the facilitator assigns one (US-03). */
export function WaitingForTeam({
  playerName,
  sessionId,
}: {
  playerName: string;
  sessionId: string;
}) {
  const { updateParticipant } = useAuth();
  const load = useCallback((signal: AbortSignal) => api.me(signal), []);
  const me = useAsync(load, { pollMs: POLL_MS });
  // The survey waits for the game kind, so a LegoScrum player is never asked about Kanban.
  // Without it (the read failed) the question is asked later, on the board or sprint page.
  const loadSession = useCallback(
    (signal: AbortSignal) => api.getSession(sessionId, signal),
    [sessionId],
  );
  const session = useAsync(loadSession);

  useEffect(() => {
    if (me.data !== null && me.data.team_id !== null) {
      updateParticipant(me.data);
    }
  }, [me.data, updateParticipant]);

  return (
    <section className="panel waiting-for-team" aria-live="polite">
      <h1>Welcome, {playerName}</h1>
      <p>Your facilitator is putting the players into teams. Your board opens here by itself.</p>
      <LoadingState label="Waiting for your team…" />
      <ErrorBanner error={me.error} />
      {session.data !== null ? <SurveyCard topic={surveyTopic(session.data.kind)} /> : null}
    </section>
  );
}

const CONFIDENCE = [1, 2, 3, 4, 5];

/**
 * The confidence question of the pilot (US-25): once before the end of the game ("pre") and
 * once after it ("post"), from 1 (not at all) to 5 (very confident).
 */
export function SurveyCard({
  refreshKey,
  topic = "Kanban",
  empty = false,
}: {
  refreshKey?: string | null;
  /** What the confidence question asks about: Kanban (Startup Flow) or Scrum (LegoScrum). */
  topic?: string;
  /** Say so when no question is open (the Survey section), instead of showing nothing. */
  empty?: boolean;
}) {
  const load = useCallback((signal: AbortSignal) => api.mySurvey(signal), []);
  const survey = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey });
  const action = useAction();
  const [answered, setAnswered] = useState<MySurvey | null>(null);
  const phase = survey.data?.open_phase ?? null;

  const answer = async (confidence: number) => {
    if (phase === null) {
      return;
    }
    const result = await action.run(() => api.answerSurvey(phase, confidence));
    if (result !== undefined) {
      setAnswered(result);
      await survey.reload();
    }
  };

  if (phase === null) {
    if (answered !== null) {
      return (
        <p className="survey-thanks" role="status">
          Thank you for your answer.
        </p>
      );
    }
    return empty ? (
      <section className="panel survey" aria-labelledby="survey-title">
        <h2 id="survey-title">Confidence question</h2>
        <p className="muted">
          No question is open now. Your facilitator asks once before the end of the game and once
          after it; the question then appears here.
        </p>
      </section>
    ) : null;
  }
  return (
    <section className="panel survey" aria-labelledby="survey-title">
      <h2 id="survey-title">How confident are you in {topic}?</h2>
      <p className="hint">
        {phase === "pre" ? "Before the game" : "After the game"}: 1 means not at all, 5 means very
        confident. Your facilitator sees the answers under your name.
      </p>
      <div className="survey-scale" role="group" aria-label="Confidence from 1 to 5">
        {CONFIDENCE.map((value) => (
          <button
            key={value}
            type="button"
            className="secondary"
            aria-label={`${value} of 5`}
            disabled={action.busy}
            onClick={() => void answer(value)}
          >
            {value}
          </button>
        ))}
      </div>
      <ErrorBanner error={action.error} />
    </section>
  );
}

/**
 * The retrospective feedback the facilitator approved for the team (US-23): each feedback is
 * its own block, the newest open, older ones folded (feedback of 13 December).
 */
export function FeedbackCard({ feedback }: { feedback: TeamFeedback[] }) {
  return (
    <section className="panel feedback" aria-labelledby="feedback-title">
      <h2 id="feedback-title">Feedback from your facilitator</h2>
      {feedback.length === 0 ? (
        <p className="muted">
          No feedback yet. Your facilitator publishes it during the game and at the end; each one
          appears here.
        </p>
      ) : (
        <FeedbackBlocks items={feedback} level={3} />
      )}
    </section>
  );
}

/** Why the player cannot act right now, or null when she can (m9). */
export function lockReason(board: Board): string | null {
  if (board.paused) {
    return "Game paused";
  }
  return inRetro(board) ? "Your team is in its retrospective" : null;
}

/** The settings of the session that a board shows: a change of one loads the board again. */
function boardSettings(
  source: Pick<GameSession, "paused" | "wip_limits_enabled" | "total_days"> | null,
): string {
  return source === null
    ? ""
    : `${source.paused}|${source.wip_limits_enabled}|${source.total_days}`;
}

function inRetro(board: Board): boolean {
  return board.retro !== undefined && board.retro !== null;
}

/** What every player of a Startup Flow team does each day (shown on the desk). */
export const DAY_INSTRUCTIONS =
  "Roll all three dice, spend points, then your captain closes the day.";

/**
 * The events that hit this team on its current day. Each team plays at its own pace, so an
 * event names the team day it hit per team (`team_days`); an event without teams (one from
 * before the teams had their own days) counts on its own day for every team.
 */
export function eventsOfTeamDay(events: GameEvent[], teamId: string, day: number): GameEvent[] {
  return events.filter((event) => {
    if (event.status !== "applied") {
      return false;
    }
    if (event.team_ids.length > 0 && !event.team_ids.includes(teamId)) {
      return false;
    }
    return (event.team_days[teamId] ?? event.day) === day;
  });
}

/** Who leads the team, in one sentence. */
function captainText(board: Board, team: TeamState | null): string {
  if (board.captain_name === null) {
    return "No captain yet: vote for one of your team below.";
  }
  const how = team?.captain_by_facilitator === true ? "set by your facilitator" : "chosen by vote";
  return board.is_captain
    ? `You are the captain (${how}): you close the day.`
    : `Your captain is ${board.captain_name} (${how}).`;
}

/**
 * Closing the day on the board itself (feedback of 22 December: it was only in the Team section
 * and could not be found): the captain's button, or who closes the day, and what is missing.
 */
export function CloseDayBar({
  board,
  busy,
  locked,
  onCloseDay,
}: {
  board: Board;
  busy: boolean;
  /** Why nobody can act now (paused, retrospective), or null. */
  locked: string | null;
  /** Resolves to true when the day was closed. */
  onCloseDay: () => Promise<boolean>;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const { allowed, reasons } = board.close_day;
  const unused = board.dice.reduce((sum, die) => sum + die.points_left, 0);
  let note = reasons.join(" ");
  if (allowed) {
    note =
      unused > 0
        ? `The day can be closed. You do not have to use every point: ${pluralize(unused, "unused point")} will be lost.`
        : "The day can be closed.";
  }

  const close = async () => {
    // The button is disabled on the new day, which drops the focus: the heading takes it.
    if (await onCloseDay()) {
      headingRef.current?.focus({ preventScroll: true });
    }
  };

  return (
    <section className="panel close-day-bar" aria-labelledby="close-day-title">
      <h2 id="close-day-title" ref={headingRef} tabIndex={-1}>
        End of day {board.day}
      </h2>
      <p className="hint" id="close-day-note" aria-live="polite">
        {note}
      </p>
      {board.is_captain ? (
        <button
          type="button"
          className="close-day"
          disabled={busy || locked !== null || !allowed}
          aria-describedby="close-day-note"
          onClick={() => void close()}
        >
          Close day {board.day}
        </button>
      ) : (
        <p className="hint">
          {board.captain_name === null
            ? "Your team needs a captain to close the day: vote under Team."
            : `Your captain ${board.captain_name} closes the day.`}
        </p>
      )}
    </section>
  );
}

/**
 * The team's day (feedback of 12 December): the instructions, who the captain is, what is still
 * missing before the day can be closed, the captain's "Close day N" and the captain vote.
 */
export function CaptainPanel({
  board,
  team,
  participantId,
  busy,
  finished,
  locked,
  onVote,
  onCloseDay,
}: {
  board: Board;
  /** The team with its members and votes; null until it has loaded. */
  team: TeamState | null;
  participantId: string;
  busy: boolean;
  finished: boolean;
  /** Why nobody can act now (paused), or null. */
  locked: string | null;
  /** Resolves to true when the vote was saved. */
  onVote: (participantId: string, name: string) => Promise<boolean>;
  /** Resolves to true when the day was closed. */
  onCloseDay: () => Promise<boolean>;
}) {
  const [choice, setChoice] = useState<string | null>(null);
  // The player reopened the vote form with "Change vote".
  const [changing, setChanging] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const changeRef = useRef<HTMLButtonElement>(null);
  // Where the focus goes once the form has opened or closed (WCAG 2.4.3).
  const focusNext = useRef<"form" | "change" | null>(null);
  const members = team?.votes ?? [];
  // The server sends the player's own vote (BoardOut.my_vote_id); an older answer has none.
  const myVote = board.my_vote_id ?? null;
  const chosen = choice ?? myVote ?? "";
  const started = board.day > 0;
  const canClose = started && !finished && locked === null && board.close_day.allowed;
  // Feedback of 13 December: once the player has voted, the form gives way to her vote.
  const showForm = !finished && members.length > 0 && (myVote === null || changing);
  const showVote = !finished && myVote !== null && !changing;
  let votedFor = "";
  if (myVote === participantId) {
    votedFor = "yourself";
  } else if (myVote !== null) {
    votedFor = members.find((item) => item.participant_id === myVote)?.display_name ?? "";
  }

  useEffect(() => {
    const wanted = focusNext.current;
    if (wanted === "form" && showForm) {
      focusNext.current = null;
      const form = formRef.current;
      (
        form?.querySelector<HTMLInputElement>("input[type=radio]:checked") ??
        form?.querySelector<HTMLInputElement>("input[type=radio]")
      )?.focus();
    } else if (wanted === "change" && showVote) {
      focusNext.current = null;
      changeRef.current?.focus();
    }
  }, [showForm, showVote]);

  const vote = async (event: FormEvent) => {
    event.preventDefault();
    const member = members.find((item) => item.participant_id === chosen);
    if (member !== undefined && (await onVote(member.participant_id, member.display_name))) {
      focusNext.current = "change";
      setChanging(false);
      setChoice(null);
    }
  };

  const openForm = () => {
    focusNext.current = "form";
    setChanging(true);
  };

  const keepVote = () => {
    focusNext.current = "change";
    setChanging(false);
    setChoice(null);
  };

  const closeDay = async () => {
    // The button stays but is disabled on the new day until its conditions are met, which
    // drops the focus: the heading of the panel takes it (WCAG 2.4.3).
    if (await onCloseDay()) {
      headingRef.current?.focus({ preventScroll: true });
    }
  };

  return (
    <section className="panel captain" aria-labelledby="team-day-title">
      <h2 id="team-day-title" ref={headingRef} tabIndex={-1}>
        Your team&apos;s day
      </h2>
      {finished ? null : <p className="day-instructions">{DAY_INSTRUCTIONS}</p>}
      <p aria-live="polite">{captainText(board, team)}</p>
      {started && !finished && board.close_day.reasons.length > 0 ? (
        <div aria-live="polite">
          <p className="hint" id="close-day-reasons-title">
            Before the day can be closed:
          </p>
          <ul className="close-reasons" aria-labelledby="close-day-reasons-title">
            {board.close_day.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {board.is_captain && started && !finished ? (
        <button
          type="button"
          className="close-day"
          disabled={busy || !canClose}
          aria-describedby={
            board.close_day.reasons.length > 0 ? "close-day-reasons-title" : undefined
          }
          onClick={() => void closeDay()}
        >
          Close day {board.day}
        </button>
      ) : null}
      {showVote ? (
        <div className="my-vote">
          <p>
            {votedFor === "" ? "You have voted." : `You voted for ${votedFor}.`}
            {team?.captain_by_facilitator === true
              ? " Your facilitator set the captain for now."
              : ""}
          </p>
          <button
            type="button"
            ref={changeRef}
            className="secondary small"
            disabled={busy || locked !== null}
            onClick={openForm}
          >
            Change vote
          </button>
        </div>
      ) : null}
      {showForm ? (
        <form className="captain-vote" ref={formRef} onSubmit={(event) => void vote(event)}>
          <fieldset>
            <legend>Vote for your captain</legend>
            {team?.captain_by_facilitator === true ? (
              <p className="hint">
                Your facilitator set the captain; the votes count again if she hands the choice back
                to the team.
              </p>
            ) : (
              <p className="hint">Most votes wins; a tie goes to who joined first.</p>
            )}
            {members.map((member) => (
              <label key={member.participant_id} className="choice">
                <input
                  type="radio"
                  name="captain-vote"
                  value={member.participant_id}
                  checked={chosen === member.participant_id}
                  onChange={() => setChoice(member.participant_id)}
                />
                {member.display_name}
                {member.participant_id === participantId ? " (you)" : ""}:{" "}
                {pluralize(member.votes, "vote")}
              </label>
            ))}
          </fieldset>
          <div className="vote-actions">
            <button
              type="submit"
              className="secondary"
              disabled={busy || chosen === "" || locked !== null}
            >
              Vote
            </button>
            {changing && myVote !== null ? (
              <button type="button" className="link-button" onClick={keepVote}>
                Keep my vote
              </button>
            ) : null}
          </div>
        </form>
      ) : null}
    </section>
  );
}

/**
 * Why the die of a stage cannot be rolled today, or undefined when it can: an applied event of
 * today skips the stage (own events with an effect). Names the event like the server does.
 */
export function noRollReason(
  board: Board,
  todaysEvents: GameEvent[],
  stage: WorkStage,
): string | undefined {
  if (!board.no_roll_stages.includes(stage)) {
    return undefined;
  }
  const event = todaysEvents.find(
    (item) => item.effect === "skip_roll" && item.effect_stage === stage,
  );
  return event !== undefined ? `No roll today: ${event.title}` : "No roll today";
}

/** The toast after a roll: the face, and the points when today's rules or refactoring change them. */
export function describeRoll(roll: Dice): string {
  const face = `${stageLabel(roll.stage)} die: ${roll.value}`;
  return roll.points === roll.value ? face : `${face} → ${pluralize(roll.points, "point")}`;
}

/**
 * The technical-debt event (US-14): on its day a team may give its whole Development roll to
 * refactoring; afterwards every Development roll gives one point more.
 */
export function RefactoringOffer({
  board,
  busy,
  onRefactor,
}: {
  board: Board;
  busy: boolean;
  onRefactor: () => Promise<boolean>;
}) {
  if (board.refactored_on_day !== null) {
    return (
      <p className="refactoring-done">
        Refactored on day {board.refactored_on_day}: Development rolls give one point more.
      </p>
    );
  }
  if (!board.refactoring_available) {
    return null;
  }
  const development = board.dice.find((die) => die.stage === "development");
  const untouched = development !== undefined && development.points_left === development.points;
  return (
    <div className="refactoring-offer">
      <p>
        <strong>Technical debt.</strong> Refactor today, and every later Development roll gives one
        point more; no card gets today&apos;s Development points.
        {development === undefined ? " Roll the Development die first." : null}
      </p>
      <button
        type="button"
        className="secondary"
        disabled={busy || !untouched}
        onClick={() => void onRefactor()}
      >
        Refactor with the whole Development roll
      </button>
    </div>
  );
}

interface TeamPlayProps {
  teamId: string;
  sessionId: string;
  participantId: string;
  playerName: string;
  rejoinToken: string | null;
}

/** The sections of a player's page in a Startup Flow game (feedback of 13 December). */
export const PLAYER_SECTIONS = ["board", "team", "feedback", "survey", "help"] as const;
export type PlayerSection = (typeof PLAYER_SECTIONS)[number];

const SECTION_LABELS: Record<PlayerSection, string> = {
  board: "Board",
  team: "Team",
  feedback: "Feedback",
  survey: "Survey",
  help: "Help",
};

/** The newest feedback number the player has opened, kept per team across reloads. */
function seenKey(teamId: string): string {
  return `agilesim.feedbackSeen.${teamId}`;
}

function readSeen(teamId: string): number {
  try {
    return Number(window.localStorage.getItem(seenKey(teamId)) ?? "0") || 0;
  } catch {
    return 0;
  }
}

function writeSeen(teamId: string, number: number): void {
  try {
    window.localStorage.setItem(seenKey(teamId), String(number));
  } catch {
    // Storage off (private mode): the badge then comes back after a reload, nothing worse.
  }
}

/**
 * The badge of the Team section: the captain can close the day, or the player has not voted.
 * Null when nothing there needs her.
 */
export function teamBadge(
  board: Board,
  finished: boolean,
  locked: string | null,
): SectionBadge | null {
  if (finished) {
    return null;
  }
  if (board.day > 0 && board.is_captain && board.close_day.allowed && locked === null) {
    return { text: "Close", label: "your team's day can be closed" };
  }
  return board.my_vote_id === null ? { text: "Vote", label: "vote for your captain" } : null;
}

/** The rules a player needs while playing, in short (the Help section). */
export function RulesHelp({ rejoinToken }: { rejoinToken: string | null }) {
  return (
    <section className="panel rules-help" aria-labelledby="rules-help-title">
      <h2 id="rules-help-title">How to play</h2>
      <ul className="rules-list">
        <li>{DAY_INSTRUCTIONS}</li>
        <li>You do not have to use every point: what is left is lost when the day closes.</li>
        <li>
          A die gives points to cards of its own stage: one point crosses out one square. Points of
          another stage are help: they count half, rounded down, and need at least 2 points.
        </li>
        <li>
          A card finishes one stage a day. When its last square is crossed out it stays in progress
          until the day closes; the next day it is under Done, and you move it to the next column
          and work on it there.
        </li>
        <li>
          When your last day closes, the cards finished in Testing go to Done and earn their money.
        </li>
        <li>A blocked card needs points of its own stage to be unblocked.</li>
        <li>While the emergency card is on the board, every die goes to it.</li>
        <li>
          From Round 2 the work in progress limits count: a column takes no more cards than its
          limit.
        </li>
      </ul>
      {rejoinToken !== null ? (
        <details className="rejoin">
          <summary>My rejoin code</summary>
          <p>
            Keep this code to return after closing the page: <code>{rejoinToken}</code>
          </p>
        </details>
      ) : null}
    </section>
  );
}

function TeamPlay({ teamId, sessionId, participantId, playerName, rejoinToken }: TeamPlayProps) {
  const { updateParticipant } = useAuth();
  const loadVersion = useCallback(
    (signal: AbortSignal) => api.teamVersion(teamId, signal),
    [teamId],
  );
  const loadBoard = useCallback((signal: AbortSignal) => api.board(teamId, signal), [teamId]);
  const loadEvents = useCallback(
    (signal: AbortSignal) => api.listEvents(sessionId, signal),
    [sessionId],
  );
  const loadSession = useCallback(
    (signal: AbortSignal) => api.getSession(sessionId, signal),
    [sessionId],
  );
  const loadFeedback = useCallback(
    (signal: AbortSignal) => api.teamFeedback(teamId, signal),
    [teamId],
  );
  // The members of the team and their captain votes.
  const loadTeams = useCallback(
    (signal: AbortSignal) => api.listTeams(sessionId, signal),
    [sessionId],
  );
  // Only for the badge of the Survey section; the question itself loads in SurveyCard.
  const loadSurvey = useCallback((signal: AbortSignal) => api.mySurvey(signal), []);
  const openLive = useCallback(
    (signal: AbortSignal) => api.sessionLive(sessionId, signal),
    [sessionId],
  );
  const { notify } = useToast();
  // Live updates (US-04): the server pushes the changes of the team and the session over one
  // stream and the team's small version is checked at once (every second while the stream is
  // down); the data is fetched again only when the version changed.
  const live = useVersion(loadVersion, VERSION_POLL_MS, {
    stream: openLive,
    afterChange: versionAfterChange,
  });
  const section = useSection(PLAYER_SECTIONS, "board");
  // Each part of the page follows only what it depends on (22 December): a move of the team loads
  // the board alone, and a change of the session (an event for another team, the WIP limits)
  // loads the session and the events, not the boards of every player.
  const pollMs = live.live === "live" ? LIVE_DATA_POLL_MS : SAFETY_POLL_MS;
  const ofSession = sessionPart(live.version);
  const ofTeam = teamPart(live.version);
  const session = useAsync(loadSession, { pollMs, refreshKey: ofSession });
  const settings = session.data;
  const board = useAsync(loadBoard, {
    pollMs,
    refreshKey: `${ofTeam ?? ""}|${boardSettings(settings)}`,
    isCurrent: (loaded) =>
      hasTeamPart(loaded.version, ofTeam) &&
      (settings === null || boardSettings(settings) === boardSettings(loaded)),
  });
  // A planned event hits the team when its day begins, so a new day loads the events too.
  const events = useAsync(loadEvents, {
    pollMs,
    refreshKey: `${ofSession ?? ""}|${board.data?.day ?? ""}`,
  });
  const feedback = useAsync(loadFeedback, {
    pollMs,
    refreshKey: String(board.data?.feedback_count ?? live.version),
  });
  // Every vote shows in the Team section; elsewhere only a new captain matters.
  const teams = useAsync(loadTeams, {
    pollMs,
    refreshKey:
      section === "team"
        ? `team|${live.version ?? ""}`
        : `${ofSession ?? ""}|${board.data?.captain_id ?? ""}`,
  });
  // The open question changes with the game, and with the player's own answer in Survey.
  const survey = useAsync(loadSurvey, {
    pollMs,
    refreshKey: section === "survey" ? `survey|${live.version ?? ""}` : ofSession,
  });
  const action = useAction((caught) => notify(describeError(caught), "error"));
  // The chosen card, with the day and the stage it was chosen in: a new day, a move or the end of
  // the game puts it back, so the points panel never talks about yesterday's card.
  const [selected, setSelected] = useState<{ id: string; day: number; stage: string } | null>(null);
  const overRef = useRef<HTMLParagraphElement>(null);

  // New feedback (feedback of 13 December): a badge on "Feedback" until the player opens it,
  // and a toast when one arrives while the page is open.
  const feedbackItems = feedback.data ?? [];
  const newestFeedback = feedbackItems.reduce((most, item) => Math.max(most, item.number), 0);
  const [seenFeedback, setSeenFeedback] = useState(() => readSeen(teamId));
  const knownFeedback = useRef<number | null>(null);
  useEffect(() => {
    if (section === "feedback" && newestFeedback > seenFeedback) {
      setSeenFeedback(newestFeedback);
      writeSeen(teamId, newestFeedback);
    }
  }, [section, newestFeedback, seenFeedback, teamId]);
  useEffect(() => {
    if (feedback.data === null) {
      return;
    }
    const known = knownFeedback.current;
    knownFeedback.current = newestFeedback;
    if (known !== null && newestFeedback > known && section !== "feedback") {
      notify("New feedback from your facilitator: open Feedback to read it");
    }
  }, [feedback.data, newestFeedback, section, notify]);

  // M1: the facilitator may put the player into a team mid-game (or take her out in the lobby).
  // The board then answers 403; the player's own record says where she belongs now.
  const forbidden = board.error?.status === 403 || live.error?.status === 403;
  useEffect(() => {
    if (!forbidden) {
      return undefined;
    }
    const controller = new AbortController();
    api
      .me(controller.signal)
      .then((me) => {
        if (me.team_id !== teamId) {
          updateParticipant(me);
        }
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [forbidden, teamId, updateParticipant]);

  // Runs one action and refetches the board before the buttons come back, so nobody can press
  // "Move" again on a card that has already moved. Resolves to false when the action failed.
  const act = async (work: () => Promise<string>): Promise<boolean> => {
    const message = await action.run(async () => {
      try {
        return await work();
      } finally {
        await board.reload();
      }
    });
    if (message === undefined) {
      return false;
    }
    notify(message);
    return true;
  };

  const data = board.data;
  // Each team plays at its own pace: the team's board says when it has finished its last day.
  const finished = data?.finished === true || session.data?.status === "finished";
  const selectedId =
    selected !== null &&
    !finished &&
    data?.day === selected.day &&
    data.cards.some((card) => card.id === selected.id && card.stage === selected.stage)
      ? selected.id
      : null;

  // The last "Close day" takes its own button away; the message about the end gets the focus.
  const wasPlaying = useRef(false);
  useEffect(() => {
    if (finished && wasPlaying.current && document.activeElement === document.body) {
      overRef.current?.focus({ preventScroll: true });
    }
    wasPlaying.current = data !== null && !finished;
  }, [data, finished]);

  if (data === null) {
    return board.error !== null ? (
      <ErrorBanner error={board.error} />
    ) : (
      <LoadingState label="Loading your board…" />
    );
  }

  const todaysEvents = eventsOfTeamDay(events.data ?? [], teamId, data.day);
  const locked = finished ? null : lockReason(data);
  const team = (teams.data ?? []).find((item) => item.id === teamId) ?? null;

  const handleVote = async (memberId: string, name: string): Promise<boolean> => {
    const message = await action.run(async () => {
      await api.captainVote(teamId, memberId);
      await Promise.all([teams.reload(), board.reload()]);
      return memberId === participantId ? "You voted for yourself" : `You voted for ${name}`;
    });
    if (message === undefined) {
      return false;
    }
    notify(message);
    return true;
  };

  const handleCloseDay = (): Promise<boolean> =>
    act(async () => {
      const next = await api.closeTeamDay(teamId, data.day);
      if (next.retro !== undefined && next.retro !== null) {
        return `Day ${data.day} closed: time for your retrospective`;
      }
      return next.finished
        ? `Day ${data.day} closed: your team has finished the game`
        : `Day ${data.day} closed: day ${next.day} begins`;
    });

  // Resolves to false when the move failed, so the board leaves the focus where it is.
  const handleMove = (card: Card, target: string): Promise<boolean> => {
    if (finished || locked !== null) {
      return Promise.resolve(false);
    }
    return act(async () => {
      await api.moveCard(teamId, card.id, {
        to_stage: target as StageCode,
        request_id: newRequestId(),
      });
      return `ID-${card.number} moved to ${stageLabel(target)}`;
    });
  };

  const handleRefactor = (): Promise<boolean> =>
    act(async () => {
      await api.refactor(teamId);
      return "Refactored: every later Development roll gives one point more";
    });

  const handleRoll = (stage: WorkStage): Promise<boolean> =>
    act(async () => {
      const roll = await api.rollDie(teamId, stage);
      return describeRoll(roll);
    });

  const unseen = feedbackItems.filter((item) => item.number > seenFeedback).length;
  const badges: Record<PlayerSection, SectionBadge | null> = {
    board: null,
    team: teamBadge(data, finished, locked),
    feedback:
      unseen > 0
        ? { text: String(unseen), label: `${unseen} new feedback${unseen === 1 ? "" : "s"}` }
        : null,
    survey:
      survey.data !== null && survey.data.open_phase !== null
        ? { text: "New", label: "a question is open" }
        : null,
    help: null,
  };
  const items: SectionItem<PlayerSection>[] = PLAYER_SECTIONS.map((id) => ({
    id,
    label: SECTION_LABELS[id],
    badge: badges[id],
  }));

  const top = (
    <header className="status-bar play-top">
      <div className="status-bar-title">
        <h1>Your board</h1>
        <div className="status-line">
          <p className="muted">
            Playing as {playerName}
            {team !== null ? ` in ${team.name}` : ""}
          </p>
          <LiveIndicator status={live.live} />
        </div>
      </div>
      <DayStrip
        day={data.day}
        total={data.total_days}
        note={data.wip_limits_enabled ? "WIP limits on" : undefined}
      />
      {finished ? null : (
        // The timer belongs to the session, which is loaded again when it is set.
        <GameTimer
          secondsLeft={
            session.data === null ? data.timer_seconds_left : session.data.timer_seconds_left
          }
          paused={data.paused}
        />
      )}
      {/* The global status stays in view on every section (and is read out when it changes). */}
      <div className="status-bar-alerts" aria-live="polite">
        {data.paused && !finished ? (
          <p className="banner banner-warning" role="status">
            <strong>Game paused.</strong> Your facilitator stopped the game for a moment; you can
            look at the board, and you can roll, spend and move again when the game resumes.
          </p>
        ) : null}
        {inRetro(data) && !finished ? (
          <p className="banner banner-warning" role="status">
            <strong>Retrospective.</strong> Your team does not play until your facilitator ends it;
            the numbers are on the Board.
          </p>
        ) : null}
        {data.emergency_open && !finished ? (
          <p className="banner banner-error" role="status">
            <strong>All dice go to the emergency card</strong> until it is in Done.
          </p>
        ) : null}
        {finished ? (
          <p className="today-event" role="status" ref={overRef} tabIndex={-1}>
            <strong>The game is over.</strong> Your facilitator will show the results.
          </p>
        ) : null}
      </div>
    </header>
  );

  return (
    <SectionLayout items={items} active={section} top={top} variant="tabs">
      {section === "board" ? (
        <>
          {data.retro !== undefined && data.retro !== null && !finished ? (
            <TeamRetro retro={data.retro} />
          ) : null}
          {/* The notes of the day stand above the desk and the board, so the dice stay in view. */}
          <div className="day-notes">
            {finished || locked !== null ? null : (
              <p className="day-instructions">{DAY_INSTRUCTIONS}</p>
            )}
            {todaysEvents.map((event) => (
              <p key={event.id} className="today-event" role="status">
                <strong>{event.title}.</strong> {event.description}
              </p>
            ))}
          </div>
          <div className="play">
            {/* After the last day there is nothing to roll or spend: the board alone. */}
            {finished ? null : (
              <aside className="desk" aria-label="Your desk">
                <section className="panel" aria-labelledby="dice-title">
                  <h2 id="dice-title">Dice</h2>
                  {data.rules_today.length > 0 ? (
                    <ul className="day-rules" aria-label="Rules of today">
                      {data.rules_today.map((rule, index) => (
                        <li key={`${index}-${rule}`}>{rule}</li>
                      ))}
                    </ul>
                  ) : null}
                  <ul className="dice-row">
                    {WORK_STAGES.map((stage) => (
                      <DieTray
                        key={stage}
                        stage={stage}
                        die={data.dice.find((item) => item.stage === stage)}
                        disabled={action.busy || data.day === 0 || locked !== null}
                        noRoll={noRollReason(data, todaysEvents, stage)}
                        onRoll={handleRoll}
                      />
                    ))}
                  </ul>
                  <RefactoringOffer
                    board={data}
                    busy={action.busy || locked !== null}
                    onRefactor={handleRefactor}
                  />
                </section>

                <SpendPanel
                  board={data}
                  selectedId={selectedId}
                  busy={action.busy}
                  locked={locked}
                  onClear={() => setSelected(null)}
                  onSpend={(card, source, points, help) =>
                    void act(async () => {
                      const result = await api.spend(teamId, {
                        card_id: card.id,
                        source_stage: source,
                        points,
                        request_id: newRequestId(),
                        help,
                      });
                      return describeSpend(card, result);
                    })
                  }
                />
                {data.day === 0 ? null : (
                  <CloseDayBar
                    board={data}
                    busy={action.busy}
                    locked={locked}
                    onCloseDay={handleCloseDay}
                  />
                )}
              </aside>
            )}

            <section className="board-area" aria-label="Team board">
              <BoardView
                board={data}
                onMove={finished ? undefined : handleMove}
                onSelect={
                  finished
                    ? undefined
                    : (card) => setSelected({ id: card.id, day: data.day, stage: card.stage })
                }
                selectedCardId={selectedId}
                busy={action.busy || locked !== null}
              />
            </section>
          </div>
        </>
      ) : null}

      {section === "team" ? (
        <CaptainPanel
          board={data}
          team={team}
          participantId={participantId}
          busy={action.busy}
          finished={finished}
          locked={locked}
          onVote={handleVote}
          onCloseDay={handleCloseDay}
        />
      ) : null}

      {section === "feedback" ? <FeedbackCard feedback={feedbackItems} /> : null}

      {section === "survey" ? (
        <SurveyCard refreshKey={live.version} topic={surveyTopic("kanban")} empty />
      ) : null}

      {section === "help" ? <RulesHelp rejoinToken={rejoinToken} /> : null}
    </SectionLayout>
  );
}

function pluralize(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

/** What the toast says after points were spent; it names the unblocking, which has no squares. */
export function describeSpend(card: Card, result: SpendResult): string {
  const left = `${pluralize(result.points_left, "point")} left`;
  if (card.is_blocked && !result.card.is_blocked) {
    return `ID-${card.number} is unblocked; ${left}`;
  }
  if (card.is_blocked) {
    return `Points went to unblocking ID-${card.number}; ${left}`;
  }
  // US-09 AC2: help counts half, rounded down; the player sees what the rounding cost.
  const lost =
    result.points_lost_to_rounding > 0
      ? `; ${pluralize(result.points_lost_to_rounding, "point")} lost to rounding`
      : "";
  if (result.squares_crossed > 0) {
    return `Crossed out ${pluralize(result.squares_crossed, "square")}${lost}; ${left}`;
  }
  return `Points used${lost}; ${left}`;
}

/**
 * What the chosen card still needs from its own stage, and the points of that stage's die
 * (feedback of 13 December): "ID-104 needs 3 Development points; you have 5".
 */
export function spendNeed(card: Card, board: Board): string {
  const stage = stageLabel(card.stage);
  const have = board.dice.find((die) => die.stage === card.stage)?.points_left ?? 0;
  const left = card.squares_left[card.stage] ?? 0;
  if (card.is_blocked) {
    return `ID-${card.number} is blocked: ${stage} points unblock it; you have ${have}`;
  }
  if (left === 0) {
    return `ID-${card.number} needs no more ${stage} points`;
  }
  return `ID-${card.number} needs ${pluralize(left, `${stage} point`)}; you have ${have}`;
}

/**
 * The most points of ``source`` that this card can use (feedback of 22 December: the form offered
 * 3 points for a card that needed 2, and the server refused them). Help counts half.
 */
export function usablePoints(card: Card, source: string): number {
  if (card.is_blocked) {
    return card.unblock_points_left ?? SPEND_MAX;
  }
  const squares = card.squares_left[card.stage] ?? 0;
  return card.stage === source ? squares : squares * 2;
}

function isWorkStage(code: string): code is WorkStage {
  return WORK_STAGES.some((stage) => stage === code);
}

/**
 * Spending the dice points (US-08, US-09). Points go to cards of the die's own stage with
 * "Spend". Giving them to a card of another stage is a separate action, "Give as help": it
 * counts half (rounded down) and needs at least 2 points.
 */
export function SpendPanel({
  board,
  selectedId,
  busy,
  locked = null,
  onSpend,
  onClear,
}: {
  board: Board;
  selectedId: string | null;
  busy: boolean;
  /** Why nobody can spend now (paused), or null. */
  locked?: string | null;
  onSpend: (card: Card, source: WorkStage, points: number, help: boolean) => void;
  /** Puts the chosen card back: on a phone the panel then leaves the bottom of the screen. */
  onClear?: () => void;
}) {
  // The die the player picked, for the card she picked it for; a new card starts with its own
  // stage's die.
  const [picked, setPicked] = useState<{ cardId: string | null; stage: WorkStage } | null>(null);
  const [points, setPoints] = useState(1);
  const card = board.cards.find((item) => item.id === selectedId);
  const slotRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const roomRef = useRef(0);
  const cardId = card?.id ?? null;

  // Below the laptop layout the panel of a chosen card leaves its place for the bottom of the
  // window. Its place keeps the height, so the board under it does not jump...
  useLayoutEffect(() => {
    const slot = slotRef.current;
    if (slot === null) {
      return undefined;
    }
    if (cardId !== null) {
      slot.style.minHeight = `${roomRef.current}px`;
      return undefined;
    }
    slot.style.minHeight = "";
    const measure = () => {
      roomRef.current = slot.offsetHeight;
    };
    measure();
    // Also after a turn of the tablet or a new font size.
    if (typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const observer = new ResizeObserver(measure);
    observer.observe(slot);
    return () => observer.disconnect();
  }, [cardId]);

  // ...and the page moves only when the panel would cover the card it is about.
  useEffect(() => {
    const panel = panelRef.current;
    const chosenCard = document.querySelector(".card-selected");
    if (cardId === null || panel === null || chosenCard === null) {
      return;
    }
    if (getComputedStyle(panel).position === "fixed") {
      const hidden =
        chosenCard.getBoundingClientRect().bottom + 12 - (window.innerHeight - panel.offsetHeight);
      if (hidden > 0) {
        window.scrollBy({ top: hidden, behavior: prefersReducedMotion() ? "auto" : "smooth" });
      }
    }
  }, [cardId]);

  const close = () => {
    // The panel's button disappears with it: "Work on it" of the same card takes the focus back.
    const back = document.querySelector<HTMLElement>(".card-selected .card-actions button");
    onClear?.();
    back?.focus({ preventScroll: true });
  };

  const withPoints = board.dice.filter((die) => die.points_left > 0);
  const pickedStage = picked !== null && picked.cardId === selectedId ? picked.stage : null;
  const own = card === undefined ? undefined : withPoints.find((die) => die.stage === card.stage);
  const chosen = withPoints.find((die) => die.stage === pickedStage) ?? own ?? withPoints[0];
  const useful =
    card !== undefined && chosen !== undefined ? usablePoints(card, chosen.stage) : SPEND_MAX;
  const available = Math.max(1, Math.min(chosen?.points_left ?? 1, SPEND_MAX, useful));
  const amount = Math.min(Math.max(points, 1), available);
  const inWorkStage = card !== undefined && isWorkStage(card.stage);
  const help = card !== undefined && chosen !== undefined && chosen.stage !== card.stage;
  const emergencyFirst = board.emergency_open && card !== undefined && !card.is_emergency;
  // A card finished today waits for the night; a finished one from before can move on.
  const complete = card !== undefined && inWorkStage && !canTakePoints(card);
  const ready =
    locked === null && inWorkStage && chosen !== undefined && !emergencyFirst && !complete;
  const canSpend = ready && !help;
  const canHelp = ready && help && amount >= HELP_MIN_POINTS && card?.is_blocked === false;

  const send = (asHelp: boolean) => {
    if (card !== undefined && chosen !== undefined && isWorkStage(chosen.stage)) {
      onSpend(card, chosen.stage, amount, asHelp);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (canSpend) {
      send(false);
    }
  };

  let hint = "";
  if (locked !== null) {
    hint = `${locked}.`;
  } else if (card === undefined) {
    hint = "Press “Work on it” on a card in Analysis, Development or Testing.";
  } else if (!inWorkStage) {
    hint = "This card is not in a work stage. Pick another one.";
  } else if (complete) {
    hint = `${waitText(card, board.day, board.total_days) ?? "Move it to the next column"}. Pick another card.`;
  } else if (withPoints.length === 0) {
    hint = "Roll a die first, or all of today’s points are used.";
  } else if (emergencyFirst) {
    hint = "All dice go to the emergency card. Work on it first.";
  } else if (help && chosen !== undefined) {
    if (card.is_blocked) {
      hint = `Card blocked: only ${stageLabel(card.stage)} points can unblock it.`;
    } else if (amount < HELP_MIN_POINTS) {
      hint = `Help from ${stageLabel(chosen.stage)} counts half, so it needs at least 2 points.`;
    } else {
      const squares = Math.floor(amount / 2);
      const lost = amount % 2;
      hint =
        `Help from ${stageLabel(chosen.stage)} counts half: ${pluralize(amount, "point")} ` +
        `cross out ${pluralize(squares, "square")}` +
        (lost > 0 ? `, ${pluralize(lost, "point")} lost to rounding.` : ".");
    }
  } else if (chosen !== undefined) {
    hint = `${stageLabel(chosen.stage)} points go to ${stageLabel(chosen.stage)} cards.`;
  }

  return (
    // On a phone the panel of a chosen card stays at the bottom of the screen (styles.css), so
    // the player spends points without scrolling away from the board.
    <div className="spend-slot" ref={slotRef}>
      <section
        ref={panelRef}
        className={`panel spend${card !== undefined ? " spend-open" : ""}`}
        aria-label="Spend points"
      >
        <div className="spend-head">
          <h2>Spend points</h2>
          {card !== undefined && onClear !== undefined ? (
            <button type="button" className="secondary small spend-close" onClick={close}>
              Close
            </button>
          ) : null}
        </div>
        <div className={`spend-target${card !== undefined ? ` stage-${card.stage}` : ""}`}>
          <p className="spend-card">
            {card !== undefined ? (
              <>
                <strong>ID-{card.number}</strong> {card.title}
              </>
            ) : (
              <span className="muted">No card chosen</span>
            )}
          </p>
          {/* Always in the page, so the change is read out when a card is chosen. */}
          <p className="spend-need" aria-live="polite">
            {card !== undefined && inWorkStage ? spendNeed(card, board) : ""}
          </p>
        </div>
        <form onSubmit={handleSubmit}>
          <div className="source-group" role="radiogroup" aria-label="Spend from die">
            {WORK_STAGES.map((stage) => {
              const left = board.dice.find((die) => die.stage === stage)?.points_left ?? 0;
              const active = chosen?.stage === stage;
              return (
                <button
                  key={stage}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  aria-label={`${stageLabel(stage)}, ${left} points left`}
                  disabled={left === 0}
                  className={`source stage-${stage}${active ? " active" : ""}`}
                  onClick={() => setPicked({ cardId: selectedId, stage })}
                >
                  <span>{stageLabel(stage)}</span>
                  <strong>{left}</strong>
                </button>
              );
            })}
          </div>
          <div className="stepper">
            <button
              type="button"
              className="secondary step"
              aria-label="Fewer points"
              disabled={amount <= 1}
              onClick={() => setPoints(amount - 1)}
            >
              −
            </button>
            <output aria-label="Points to spend" aria-live="polite">
              {amount}
            </output>
            <button
              type="button"
              className="secondary step"
              aria-label="More points"
              disabled={amount >= available}
              onClick={() => setPoints(amount + 1)}
            >
              +
            </button>
            <button type="submit" className="spend-go" disabled={busy || !canSpend}>
              Spend
            </button>
            {help ? (
              <button
                type="button"
                className="spend-go spend-help"
                disabled={busy || !canHelp}
                onClick={() => send(true)}
              >
                Give as help
              </button>
            ) : null}
          </div>
        </form>
        <p className="hint" aria-live="polite">
          {hint}
        </p>
      </section>
    </div>
  );
}
