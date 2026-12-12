import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";

import { AssistantPanel } from "../components/AssistantPanel";
import { CloseDayCheck, waitingEvents, type CloseChoice } from "../components/CloseDayCheck";
import { DashboardPanel } from "../components/DashboardPanel";
import { DayStrip } from "../components/DayStrip";
import { ErrorBanner } from "../components/ErrorBanner";
import { EventsPanel } from "../components/EventsPanel";
import { LoadingState } from "../components/LoadingState";
import { ResultsPanel } from "../components/ResultsPanel";
import { RoundsPanel } from "../components/RoundsPanel";
import { DayTimer } from "../components/DayTimer";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import { StepBar } from "../components/StepBar";
import { SurveyPanel } from "../components/SurveyPanel";
import { TeamBoardViewer } from "../components/TeamBoardViewer";
import { TeamsPanel } from "../components/TeamsPanel";
import { FIRST_ROUND_LAST_DAY, GAME_DAYS, SAFETY_POLL_MS, VERSION_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { useVersion } from "../hooks/useVersion";
import { api } from "../services/api";
import type { GameEvent, GameSession } from "../types/api";
import { ScrumSessionView } from "./ScrumSessionView";

interface OpenCheck {
  waiting: GameEvent[];
  offerWipLimits: boolean;
}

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
  // Live updates (US-21: within 2 s): the version of the session and its boards is asked for
  // every second; the panels fetch their data again only when it changes.
  const live = useVersion(loadVersion, VERSION_POLL_MS);
  const version = live.version;
  const session = useAsync(loadSession, { pollMs: SAFETY_POLL_MS, refreshKey: version });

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
    return <ScrumSessionView game={game} version={version} onSessionChanged={reloadSession} />;
  }
  return <KanbanSession game={game} version={version} reloadSession={reloadSession} />;
}

/** The facilitator's page of a Startup Flow (Kanban) session. */
function KanbanSession({
  game,
  version,
  reloadSession,
}: {
  game: GameSession;
  version: string | null;
  reloadSession: () => void;
}) {
  const sessionId = game.id;
  const loadTeams = useCallback(
    (signal: AbortSignal) => api.listTeams(sessionId, signal),
    [sessionId],
  );
  const loadStep = useCallback((signal: AbortSignal) => api.step(sessionId, signal), [sessionId]);
  const loadEvents = useCallback(
    (signal: AbortSignal) => api.listEvents(sessionId, signal),
    [sessionId],
  );
  const refresh = { pollMs: SAFETY_POLL_MS, refreshKey: version };
  const teams = useAsync(loadTeams, refresh);
  const step = useAsync(loadStep, refresh);
  const events = useAsync(loadEvents, refresh);
  const action = useAction();
  const [check, setCheck] = useState<OpenCheck | null>(null);
  const [timerMinutes, setTimerMinutes] = useState(10);
  const closeRef = useRef<HTMLButtonElement>(null);
  // "Close day" is disabled while the day closes or the check is open, which drops the focus.
  // Once that is over it gets the focus back (WCAG 2.4.3), if it is enabled at that moment: a
  // later enabling (the event of the next day decided) must not pull the focus from elsewhere.
  const refocusClose = useRef(false);
  const closeAllowed = step.data?.close_allowed !== false;

  useEffect(() => {
    if (!refocusClose.current || check !== null || action.busy) {
      return;
    }
    refocusClose.current = false;
    const button = closeRef.current;
    if (button !== null && !button.disabled) {
      button.focus();
    }
  }, [check, action.busy]);

  const teamList = teams.data ?? [];
  const running = game.status === "running";

  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    reloadSession();
    teams.reload();
    step.reload();
    events.reload();
  };

  // US-24: the assistant words only today's scheduled event while it still waits.
  const scheduledToday =
    waitingEvents(events.data ?? []).find(
      (event) => event.source === "template" && event.day === game.current_day,
    ) ?? null;

  const finishing = game.current_day >= GAME_DAYS;

  // Closing a day first looks for what is still open; if nothing is, the day closes at once.
  const handleClose = async () => {
    refocusClose.current = true;
    const latest = await action.run(() => api.listEvents(game.id));
    if (latest === undefined) {
      return;
    }
    const waiting = waitingEvents(latest);
    const offerWipLimits = game.current_day === FIRST_ROUND_LAST_DAY && !game.wip_limits_enabled;
    if (waiting.length === 0 && !offerWipLimits) {
      await run(() => api.nextDay(game.id));
    } else {
      setCheck({ waiting, offerWipLimits });
    }
  };

  // Only the events shown in the dialog are dismissed (m6); one that appeared meanwhile stops
  // the closing with a message instead of being dismissed unseen.
  const confirmClose = async ({ switchOnWipLimits, dismissEventIds }: CloseChoice) => {
    refocusClose.current = true;
    setCheck(null);
    await run(async () => {
      if (switchOnWipLimits) {
        await api.setWipLimits(game.id, true);
      }
      return api.nextDay(game.id, dismissEventIds);
    });
  };

  // The limits are switched on from day 4 and stay on in Round 2 (US-15, m7).
  const canToggleWip =
    running &&
    game.current_day >= FIRST_ROUND_LAST_DAY &&
    !(game.wip_limits_enabled && game.current_day > FIRST_ROUND_LAST_DAY);

  return (
    <section>
      <header className="session-head">
        <div>
          <h1>{game.name}</h1>
          <span className={`status status-${game.status}`}>{game.status}</span>
          {game.wip_limits_enabled ? <span className="chip">WIP limits on</span> : null}
          {game.paused ? <span className="chip chip-paused">Paused</span> : null}
        </div>
        <div className="join-ticket">
          <span>Join code</span>
          <code className="join-code">{game.join_code}</code>
        </div>
      </header>

      <div className="panel control-bar">
        <DayStrip day={game.status === "lobby" ? 0 : game.current_day} />
        {game.status === "lobby" ? (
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
            ref={closeRef}
            type="button"
            disabled={action.busy || check !== null || !closeAllowed}
            onClick={() => void handleClose()}
          >
            {finishing ? "Finish the game" : `Close day ${game.current_day}`}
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
        {canToggleWip ? (
          <button
            type="button"
            className="secondary"
            disabled={action.busy}
            onClick={() => void run(() => api.setWipLimits(game.id, !game.wip_limits_enabled))}
          >
            {game.wip_limits_enabled ? "Switch off WIP limits" : "Switch on WIP limits"}
          </button>
        ) : null}
        {running && check !== null ? (
          <CloseDayCheck
            day={game.current_day}
            finishing={finishing}
            waiting={check.waiting}
            offerWipLimits={check.offerWipLimits}
            busy={action.busy}
            onConfirm={(choice) => void confirmClose(choice)}
            onCancel={() => {
              refocusClose.current = true;
              setCheck(null);
            }}
          />
        ) : null}
        {running ? (
          <div className="timer-controls">
            <DayTimer secondsLeft={game.timer_seconds_left} paused={game.paused} />
            <label className="timer-minutes">
              Minutes
              <input
                type="number"
                min={1}
                max={60}
                value={timerMinutes}
                onChange={(event) => setTimerMinutes(Number(event.target.value))}
              />
            </label>
            <button
              type="button"
              className="secondary"
              disabled={action.busy || timerMinutes < 1 || timerMinutes > 60}
              onClick={() => void run(() => api.setTimer(game.id, timerMinutes))}
            >
              {game.timer_seconds_left === null ? "Start day timer" : "Restart day timer"}
            </button>
            {game.timer_seconds_left !== null ? (
              <button
                type="button"
                className="secondary"
                disabled={action.busy}
                onClick={() => void run(() => api.setTimer(game.id, 0))}
              >
                Stop timer
              </button>
            ) : null}
          </div>
        ) : null}
        {step.data !== null ? (
          <StepBar
            step={step.data}
            onHelpOpened={() => void api.openHelp(game.id).catch(() => undefined)}
          />
        ) : null}
        <ErrorBanner error={action.error} />
        {game.status === "lobby" && teamList.length === 0 ? (
          <p className="card-meta">Add at least one team to start.</p>
        ) : null}
      </div>

      <div className="grid-two">
        <TeamsPanel
          sessionId={game.id}
          teams={teamList}
          canAdd={game.status === "lobby"}
          onChanged={teams.reload}
        />
        <EventsPanel
          sessionId={game.id}
          running={running}
          currentDay={game.current_day}
          aiFreeText={game.ai_free_text}
          version={version}
          onChange={() => {
            step.reload();
            events.reload();
          }}
        />
      </div>

      {game.status !== "lobby" ? <DashboardPanel sessionId={game.id} version={version} /> : null}

      <ParticipantsPanel
        sessionId={game.id}
        teams={teamList}
        canAssign={game.status !== "finished"}
        lobby={game.status === "lobby"}
        version={version}
      />

      <AssistantPanel
        sessionId={game.id}
        status={game.status}
        teams={teamList}
        aiFreeText={game.ai_free_text}
        scheduledEvent={scheduledToday}
        onSessionChanged={() => {
          reloadSession();
          events.reload();
        }}
      />

      {game.status !== "lobby" ? (
        <>
          <RoundsPanel sessionId={game.id} version={version} />
          <ResultsPanel sessionId={game.id} version={version} />
          <TeamBoardViewer teams={teamList} canCorrect={running} version={version} />
        </>
      ) : null}

      <SurveyPanel sessionId={game.id} version={version} />
    </section>
  );
}
