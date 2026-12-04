import { useCallback, useState } from "react";
import { useParams } from "react-router-dom";

import { AssistantPanel } from "../components/AssistantPanel";
import { CloseDayCheck, waitingEvents } from "../components/CloseDayCheck";
import { DayStrip } from "../components/DayStrip";
import { ErrorBanner } from "../components/ErrorBanner";
import { EventsPanel } from "../components/EventsPanel";
import { LoadingState } from "../components/LoadingState";
import { ResultsPanel } from "../components/ResultsPanel";
import { RoundsPanel } from "../components/RoundsPanel";
import { DayTimer } from "../components/DayTimer";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import { StepBar } from "../components/StepBar";
import { TeamBoardViewer } from "../components/TeamBoardViewer";
import { TeamsPanel } from "../components/TeamsPanel";
import { FIRST_ROUND_LAST_DAY, GAME_DAYS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { GameEvent } from "../types/api";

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
  const loadTeams = useCallback(
    (signal: AbortSignal) => api.listTeams(sessionId, signal),
    [sessionId],
  );
  const loadStep = useCallback((signal: AbortSignal) => api.step(sessionId, signal), [sessionId]);
  const session = useAsync(loadSession, { pollMs: 5000 });
  const teams = useAsync(loadTeams, { pollMs: 5000 });
  // The step changes when a team rolls, so it is asked for more often than the session.
  const step = useAsync(loadStep, { pollMs: 3000 });
  const action = useAction();
  const [check, setCheck] = useState<OpenCheck | null>(null);
  const [timerMinutes, setTimerMinutes] = useState(10);

  const game = session.data;
  if (game === null) {
    return session.error !== null ? (
      <ErrorBanner error={session.error} />
    ) : (
      <LoadingState label="Loading session…" />
    );
  }

  const teamList = teams.data ?? [];
  const running = game.status === "running";

  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    session.reload();
    teams.reload();
    step.reload();
  };

  const finishing = game.current_day >= GAME_DAYS;

  // Closing a day first looks for what is still open; if nothing is, the day closes at once.
  const handleClose = async () => {
    const events = await action.run(() => api.listEvents(game.id));
    if (events === undefined) {
      return;
    }
    const waiting = waitingEvents(events);
    const offerWipLimits = game.current_day === FIRST_ROUND_LAST_DAY && !game.wip_limits_enabled;
    if (waiting.length === 0 && !offerWipLimits) {
      await run(() => api.nextDay(game.id));
    } else {
      setCheck({ waiting, offerWipLimits });
    }
  };

  const confirmClose = async ({ switchOnWipLimits }: { switchOnWipLimits: boolean }) => {
    setCheck(null);
    await run(async () => {
      if (switchOnWipLimits) {
        await api.setWipLimits(game.id, true);
      }
      return api.nextDay(game.id, true);
    });
  };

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
            type="button"
            disabled={action.busy || check !== null || step.data?.close_allowed === false}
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
        {running && game.current_day >= FIRST_ROUND_LAST_DAY ? (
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
            onCancel={() => setCheck(null)}
          />
        ) : null}
        {running ? (
          <div className="timer-controls">
            <DayTimer secondsLeft={game.timer_seconds_left} />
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
          onChange={step.reload}
        />
      </div>

      <ParticipantsPanel
        sessionId={game.id}
        teams={teamList}
        canAssign={game.status !== "finished"}
      />

      <AssistantPanel sessionId={game.id} status={game.status} teams={teamList} />

      {game.status !== "lobby" ? (
        <>
          <RoundsPanel sessionId={game.id} />
          <ResultsPanel sessionId={game.id} />
          <TeamBoardViewer teams={teamList} canCorrect={running} />
        </>
      ) : null}
    </section>
  );
}
