import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { AssistantPanel } from "../components/AssistantPanel";
import { CardTimes } from "../components/CardTimes";
import { ConfirmButton } from "../components/ConfirmButton";
import { DashboardPanel } from "../components/DashboardPanel";
import { DayStrip } from "../components/DayStrip";
import { ErrorBanner } from "../components/ErrorBanner";
import { EventsPanel } from "../components/EventsPanel";
import { FormField } from "../components/FormField";
import { LiveIndicator } from "../components/LiveIndicator";
import { LoadingState } from "../components/LoadingState";
import { FeedbackHistory } from "../components/FeedbackList";
import { GameTimer } from "../components/GameTimer";
import { LogExport, ResultsPanel } from "../components/ResultsPanel";
import { RoundsPanel } from "../components/RoundsPanel";
import { RetroPanel, retroNotice, runningRetros } from "../components/RetroPanel";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import {
  SectionLayout,
  SectionPlaceholder,
  VIEW_PARAM,
  useSection,
  type SectionBadge,
  type SectionItem,
} from "../components/SectionLayout";
import { AddCardForm, CardsEditor } from "../components/SessionCards";
import { StepBar } from "../components/StepBar";
import { SurveyPanel } from "../components/SurveyPanel";
import { TeamBoardViewer } from "../components/TeamBoardViewer";
import { TeamsPanel } from "../components/TeamsPanel";
import { useToast } from "../components/Toasts";
import {
  MAX_DAYS,
  MAX_TIMER_MINUTES,
  MIN_DAYS,
  SAFETY_POLL_MS,
  VERSION_POLL_MS,
} from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { useVersion, type LiveStatus } from "../hooks/useVersion";
import { api } from "../services/api";
import type { GameEvent, GameSession, Participant } from "../types/api";
import { validateDays } from "../utils/validation";
import { sessionPart } from "../utils/versions";
import { ScrumSessionView } from "./ScrumSessionView";

export function SessionPage() {
  const { sessionId = "" } = useParams();
  const loadSession = useCallback(
    (signal: AbortSignal) => api.getSession(sessionId, signal),
    [sessionId],
  );
  const loadVersion = useCallback(
    (signal: AbortSignal) => api.sessionVersion(sessionId, signal),
    [sessionId],
  );
  const openLive = useCallback(
    (signal: AbortSignal) => api.sessionLive(sessionId, signal),
    [sessionId],
  );
  // Live updates (US-21: within 2 s): the server pushes every change of the session and its
  // boards over one stream, and the version is checked at once (every second while the stream
  // is down); the panels fetch their data again only when it changes.
  const live = useVersion(loadVersion, VERSION_POLL_MS, { stream: openLive });
  const version = live.version;
  const session = useAsync(loadSession, {
    pollMs: SAFETY_POLL_MS,
    refreshKey: sessionPart(version),
  });

  const game = session.data;
  if (game === null) {
    return session.error !== null ? (
      <ErrorBanner error={session.error} />
    ) : (
      <LoadingState label="Loading session…" />
    );
  }
  const reloadSession = () => {
    void session.reload();
  };
  // A LegoScrum session (US-26) has its own page: sprints and phases instead of days and boards.
  if (game.kind === "scrum") {
    return (
      <ScrumSessionView
        game={game}
        version={version}
        live={live.live}
        onSessionChanged={reloadSession}
      />
    );
  }
  return (
    <KanbanSession game={game} version={version} live={live.live} reloadSession={reloadSession} />
  );
}

/**
 * The number of days, editable in the lobby (feedback of 12 December): 1 to 30, saved with the
 * session's settings.
 */
export function DaysSetting({
  sessionId,
  totalDays,
  onSaved,
}: {
  sessionId: string;
  totalDays: number;
  onSaved: () => void;
}) {
  const action = useAction();
  const [days, setDays] = useState(String(totalDays));
  const [problem, setProblem] = useState<string | undefined>();
  const [saved, setSaved] = useState("");

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const value = Number(days);
    const found = validateDays(days);
    setProblem(found);
    if (found !== undefined) {
      return;
    }
    const result = await action.run(() => api.updateSettings(sessionId, { total_days: value }));
    if (result !== undefined) {
      setSaved(`The game has ${result.total_days} days`);
      onSaved();
    }
  };

  return (
    <form className="inline-form days-setting" onSubmit={handleSubmit} noValidate>
      <FormField
        label="Days of the game"
        id="session-total-days"
        type="number"
        min={MIN_DAYS}
        max={MAX_DAYS}
        step={1}
        value={days}
        error={problem}
        onChange={(event) => {
          setDays(event.target.value);
          setProblem(undefined);
          setSaved("");
        }}
      />
      <button type="submit" className="secondary" disabled={action.busy}>
        Save days
      </button>
      <ErrorBanner error={action.error} />
      <p className="hint" role="status">
        {saved}
      </p>
    </form>
  );
}

/**
 * The game timer of the whole game (feedback of 13 December, it replaced the day timer): the
 * facilitator sets its length, 1 to 240 minutes, in the lobby (it then starts with the game) or
 * during the game (it starts now); "Stop" ends it. It is advisory and never blocks a team.
 */
export function GameTimerControl({
  game,
  busy,
  onSet,
}: {
  game: GameSession;
  busy: boolean;
  /** Sends the minutes (0 stops the timer). */
  onSet: (minutes: number) => void;
}) {
  const [minutes, setMinutes] = useState(String(game.timer_minutes ?? 90));
  const [problem, setProblem] = useState<string | undefined>();
  const lobby = game.status === "lobby";
  const running = game.timer_seconds_left !== null;
  const set = game.timer_minutes !== null && game.timer_minutes > 0;
  // "Stop game timer" disappears once the timer is off: the main button takes the focus.
  const submitRef = useRef<HTMLButtonElement>(null);
  const stopping = useRef(false);

  useEffect(() => {
    if (stopping.current && !running && !set) {
      stopping.current = false;
      submitRef.current?.focus();
    }
  }, [running, set]);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const value = Number(minutes);
    if (!Number.isInteger(value) || value < 1 || value > MAX_TIMER_MINUTES) {
      setProblem(`Enter 1 to ${MAX_TIMER_MINUTES} minutes`);
      return;
    }
    onSet(value);
  };

  let label = "Start game timer";
  if (lobby) {
    label = set ? "Change game timer" : "Set game timer";
  } else if (running) {
    label = "Restart game timer";
  }
  let note = "The timer counts down for the whole game; it never stops a team.";
  if (lobby && set) {
    note = `The timer starts with the game: ${game.timer_minutes} minutes.`;
  } else if (running) {
    note = "Restarting counts the full length again from now.";
  }

  return (
    <form
      className="timer-controls"
      aria-labelledby="game-timer-title"
      onSubmit={handleSubmit}
      noValidate
    >
      <h3 id="game-timer-title">Game timer</h3>
      <FormField
        label="Length in minutes"
        id="game-timer-minutes"
        type="number"
        min={1}
        max={MAX_TIMER_MINUTES}
        step={1}
        value={minutes}
        error={problem}
        onChange={(event) => {
          setMinutes(event.target.value);
          setProblem(undefined);
        }}
      />
      <button type="submit" ref={submitRef} className="secondary" disabled={busy}>
        {label}
      </button>
      {running || set ? (
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => {
            stopping.current = true;
            onSet(0);
          }}
        >
          Stop game timer
        </button>
      ) : null}
      <p className="hint">{note}</p>
    </form>
  );
}

/** The sections of the facilitator's page of a Startup Flow session (feedback of 13 December). */
export const FACILITATOR_SECTIONS = [
  "overview",
  "teams",
  "boards",
  "dashboard",
  "events",
  "retro",
  "cards",
  "assistant",
  "results",
  "participants",
  "settings",
] as const;
export type FacilitatorSection = (typeof FACILITATOR_SECTIONS)[number];

const SECTION_LABELS: Record<FacilitatorSection, string> = {
  overview: "Overview",
  teams: "Teams",
  boards: "Boards",
  dashboard: "Dashboard",
  events: "Events",
  retro: "Retrospective",
  cards: "Cards",
  assistant: "Assistant",
  results: "Results",
  participants: "Participants",
  settings: "Settings",
};

/** Events that wait for the facilitator's decision (an AI proposal not yet applied). */
export function waitingEvents(events: GameEvent[]): number {
  return events.filter(
    (event) =>
      event.planned !== true && (event.status === "proposed" || event.status === "confirmed"),
  ).length;
}

function countBadge(count: number, label: (count: number) => string): SectionBadge | null {
  return count > 0 ? { text: String(count), label: label(count) } : null;
}

/** The facilitator's page of a Startup Flow (Kanban) session. */
function KanbanSession({
  game,
  version,
  live,
  reloadSession,
}: {
  game: GameSession;
  version: string | null;
  /** The state of the page's live stream, for the indicator in the status bar. */
  live: LiveStatus;
  reloadSession: () => void;
}) {
  const sessionId = game.id;
  const loadTeams = useCallback(
    (signal: AbortSignal) => api.listTeams(sessionId, signal),
    [sessionId],
  );
  const loadStep = useCallback((signal: AbortSignal) => api.step(sessionId, signal), [sessionId]);
  // For the badges of the sidebar; the panels load their own data.
  const loadEvents = useCallback(
    (signal: AbortSignal) => api.listEvents(sessionId, signal),
    [sessionId],
  );
  const loadParticipants = useCallback(
    (signal: AbortSignal) => api.listParticipants(sessionId, signal),
    [sessionId],
  );
  const loadRetros = useCallback(
    (signal: AbortSignal) => api.sessionRetros(sessionId, signal),
    [sessionId],
  );
  const refresh = { pollMs: SAFETY_POLL_MS, refreshKey: version };
  const teams = useAsync(loadTeams, refresh);
  // Retrospectives start and end; the plays in between do not change them.
  const retros = useAsync(loadRetros, {
    pollMs: SAFETY_POLL_MS,
    refreshKey: `${sessionPart(version) ?? ""}|${(teams.data ?? [])
      .map((team) => `${team.current_day}${team.in_retro === true ? "r" : ""}`)
      .join(",")}`,
  });
  // The step guide stands on the Overview only, and it is the dearest read of the page.
  const section = useSection(FACILITATOR_SECTIONS, "overview");
  const guided = section === "overview";
  const step = useAsync(loadStep, {
    pollMs: guided ? SAFETY_POLL_MS : undefined,
    refreshKey: guided ? version : null,
  });
  // Events and participants change with the session, not with every roll of a team.
  const ofSession = { pollMs: SAFETY_POLL_MS, refreshKey: sessionPart(version) };
  const events = useAsync(loadEvents, ofSession);
  const participants = useAsync(loadParticipants, ofSession);
  const action = useAction();
  // Counts the approvals on this page, so the published history reloads at once.
  const [published, setPublished] = useState(0);

  // A retrospective that starts by itself is announced once, on whatever section she is; the
  // banner in the status bar stays until she ends it.
  const { notify } = useToast();
  const knownRetros = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (retros.data === null) {
      return;
    }
    const known = knownRetros.current;
    knownRetros.current = new Set(retros.data.map((retro) => retro.id));
    if (known === null) {
      return;
    }
    for (const retro of runningRetros(retros.data)) {
      if (retro.automatic && !known.has(retro.id)) {
        notify(retroNotice(retro));
      }
    }
  }, [retros.data, notify]);

  const teamList = teams.data ?? [];
  const openRetros = runningRetros(retros.data ?? []);
  const lobby = game.status === "lobby";
  const running = game.status === "running";
  const finished = game.status === "finished";

  const reloadAll = () => {
    reloadSession();
    teams.reload();
    step.reload();
    void retros.reload();
  };

  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    reloadAll();
  };

  const withoutTeam = (participants.data ?? []).filter(
    (participant: Participant) => participant.team_id === null,
  ).length;
  const badges: Partial<Record<FacilitatorSection, SectionBadge | null>> = {
    events: countBadge(waitingEvents(events.data ?? []), (count) =>
      count === 1 ? "1 event waits for you" : `${count} events wait for you`,
    ),
    retro: countBadge(openRetros.length, (count) =>
      count === 1 ? "1 team is in its retrospective" : `${count} teams are in a retrospective`,
    ),
    participants: countBadge(withoutTeam, (count) =>
      count === 1 ? "1 participant has no team" : `${count} participants have no team`,
    ),
  };
  const items: SectionItem<FacilitatorSection>[] = FACILITATOR_SECTIONS.map((id) => ({
    id,
    label: SECTION_LABELS[id],
    badge: badges[id] ?? null,
  }));

  const top = (
    <header className="session-head status-bar">
      <div className="status-bar-title">
        <h1>{game.name}</h1>
        {/* The game's status stays in view on every section and is read out when it changes. */}
        <div className="status-line">
          <p className="session-chips" aria-live="polite">
            <span className={`status status-${game.status}`}>{game.status}</span>
            <span className="chip">{game.total_days} days</span>
            {game.wip_limits_enabled ? <span className="chip">WIP limits on</span> : null}
            {game.paused ? <span className="chip chip-paused">Paused</span> : null}
          </p>
          <LiveIndicator status={live} />
        </div>
      </div>
      {finished ? null : (
        <GameTimer
          secondsLeft={game.timer_seconds_left}
          paused={game.paused}
          waitingMinutes={lobby ? game.timer_minutes : null}
        />
      )}
      {/* Large while the players join, small once they play. */}
      <div className={`join-ticket${lobby ? "" : " join-ticket-small"}`}>
        <span>Join code</span>
        <code className="join-code">{game.join_code}</code>
      </div>
      <div className="status-bar-alerts" aria-live="polite">
        {openRetros.map((retro) => (
          <p key={retro.id} className="banner banner-warning retro-notice">
            <span>{retroNotice(retro)}.</span>
            <Link to={{ search: `?${VIEW_PARAM}=retro` }}>Open Retrospective</Link>
          </p>
        ))}
      </div>
    </header>
  );

  return (
    <SectionLayout items={items} active={section} top={top}>
      {section === "overview" ? (
        <section className="panel overview" aria-labelledby="overview-title">
          <h2 id="overview-title">Overview</h2>
          <div className="control-bar">
            {/* Each team plays at its own pace: the strip shows the furthest team. */}
            <DayStrip
              day={lobby ? 0 : game.current_day}
              total={game.total_days}
              note={running ? "the furthest team; each team's day is under Teams" : undefined}
            />
            {lobby ? (
              <button
                type="button"
                disabled={action.busy || teamList.length === 0}
                onClick={() => void run(() => api.startGame(game.id))}
              >
                Start the game
              </button>
            ) : null}
            {running ? (
              <button
                type="button"
                className="secondary"
                disabled={action.busy}
                onClick={() => void run(() => api.pause(game.id, !game.paused))}
              >
                {game.paused ? "Resume the game" : "Pause the game"}
              </button>
            ) : null}
            {running ? (
              // The limits can be switched on and off on any day; a team's Round 2 starts at
              // its day when they were first switched on.
              <button
                type="button"
                className="secondary"
                disabled={action.busy}
                onClick={() => void run(() => api.setWipLimits(game.id, !game.wip_limits_enabled))}
              >
                {game.wip_limits_enabled ? "Switch off WIP limits" : "Switch on WIP limits"}
              </button>
            ) : null}
            {running ? (
              <ConfirmButton
                label="Finish the game"
                question="End the game for every team now?"
                busy={action.busy}
                onConfirm={() => void run(() => api.finishSession(game.id))}
              />
            ) : null}
            {step.data !== null ? (
              <StepBar
                step={step.data}
                onHelpOpened={() => void api.openHelp(game.id).catch(() => undefined)}
              />
            ) : null}
          </div>
          <ErrorBanner error={action.error} />
          {lobby && teamList.length === 0 ? (
            <p className="card-meta">Add at least one team to start.</p>
          ) : null}
          {finished ? null : (
            // No key: setting the timer must not remount the form and drop the focus.
            <GameTimerControl
              game={game}
              busy={action.busy}
              onSet={(minutes) => void run(() => api.setTimer(game.id, minutes))}
            />
          )}
        </section>
      ) : null}

      {section === "teams" ? (
        <TeamsPanel
          sessionId={game.id}
          teams={teamList}
          status={game.status}
          totalDays={game.total_days}
          paused={game.paused}
          onChanged={reloadAll}
        />
      ) : null}

      {section === "boards" ? (
        lobby ? (
          <SectionPlaceholder title="Team boards">
            Every team&apos;s board appears here when the game starts.
          </SectionPlaceholder>
        ) : (
          <TeamBoardViewer teams={teamList} canCorrect={running} version={version} />
        )
      ) : null}

      {section === "dashboard" ? (
        lobby ? (
          <SectionPlaceholder title="Dashboard">
            The dashboard compares the teams once the game has started.
          </SectionPlaceholder>
        ) : (
          <DashboardPanel sessionId={game.id} version={version} />
        )
      ) : null}

      {section === "events" ? (
        <EventsPanel
          sessionId={game.id}
          teams={teamList}
          running={running}
          lobby={game.status === "lobby"}
          totalDays={game.total_days}
          aiFreeText={game.ai_free_text}
          version={version}
          onChange={() => {
            step.reload();
            teams.reload();
            void events.reload();
          }}
          onSessionChanged={reloadSession}
        />
      ) : null}

      {section === "retro" ? (
        <RetroPanel game={game} teams={teamList} retros={retros.data ?? []} onChanged={reloadAll} />
      ) : null}

      {section === "cards" ? (
        <>
          {lobby ? <CardsEditor sessionId={game.id} version={version} /> : null}
          {running ? <AddCardForm sessionId={game.id} teams={teamList} /> : null}
          {finished ? (
            <SectionPlaceholder title="Cards">
              The game is over, so no card can be added any more.
            </SectionPlaceholder>
          ) : null}
        </>
      ) : null}

      {section === "assistant" ? (
        <div className="assistant-section">
          <AssistantPanel
            sessionId={game.id}
            status={game.status}
            teams={teamList}
            aiFreeText={game.ai_free_text}
            onSessionChanged={reloadSession}
            onFeedbackPublished={() => setPublished((count) => count + 1)}
          />
          <FeedbackHistory sessionId={game.id} version={`${version ?? ""}:${published}`} />
        </div>
      ) : null}

      {section === "results" ? (
        lobby ? (
          <SectionPlaceholder title="Results">
            The rounds and the results fill in as the teams play.
          </SectionPlaceholder>
        ) : (
          <>
            <ResultsPanel sessionId={game.id} version={version} />
            <RoundsPanel sessionId={game.id} version={version} />
            <CardTimes teams={teamList} version={version} />
          </>
        )
      ) : null}

      {section === "participants" ? (
        <>
          <ParticipantsPanel
            sessionId={game.id}
            teams={teamList}
            canAssign={!finished}
            lobby={lobby}
            version={version}
          />
          <SurveyPanel sessionId={game.id} version={version} />
        </>
      ) : null}

      {section === "settings" ? (
        <section className="panel settings" aria-labelledby="settings-title">
          <h2 id="settings-title">Settings</h2>
          {lobby ? (
            <DaysSetting
              key={game.total_days}
              sessionId={game.id}
              totalDays={game.total_days}
              onSaved={reloadSession}
            />
          ) : (
            <p>The game has {game.total_days} days; the number can change only in the lobby.</p>
          )}
          <dl className="settings-list">
            <dt>Lead Time</dt>
            <dd>
              {game.lead_time_convention === "inclusive"
                ? "The pull day counts too"
                : "Done day minus pull day"}
            </dd>
            <dt>Cycle Time</dt>
            <dd>
              {game.cycle_time_definition === "elapsed"
                ? "Equal to the Lead Time"
                : "Without the days a card waited"}
            </dd>
            <dt>Typed text to the AI</dt>
            <dd>{game.ai_free_text ? "On" : "Off: only game data goes to the AI"}</dd>
          </dl>
          {lobby ? null : <LogExport sessionId={game.id} />}
        </section>
      ) : null}
    </SectionLayout>
  );
}
