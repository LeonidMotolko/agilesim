import { useCallback, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";

import { AssistantPanel } from "../components/AssistantPanel";
import { ConfirmButton } from "../components/ConfirmButton";
import { DashboardPanel } from "../components/DashboardPanel";
import { DayStrip } from "../components/DayStrip";
import { ErrorBanner } from "../components/ErrorBanner";
import { EventsPanel } from "../components/EventsPanel";
import { FormField } from "../components/FormField";
import { LoadingState } from "../components/LoadingState";
import { ResultsPanel } from "../components/ResultsPanel";
import { RoundsPanel } from "../components/RoundsPanel";
import { DayTimer } from "../components/DayTimer";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import { AddCardForm, CardsEditor } from "../components/SessionCards";
import { StepBar } from "../components/StepBar";
import { SurveyPanel } from "../components/SurveyPanel";
import { TeamBoardViewer } from "../components/TeamBoardViewer";
import { TeamsPanel } from "../components/TeamsPanel";
import { MAX_DAYS, MIN_DAYS, SAFETY_POLL_MS, VERSION_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { useVersion } from "../hooks/useVersion";
import { api } from "../services/api";
import type { GameSession } from "../types/api";
import { validateDays } from "../utils/validation";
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
  const refresh = { pollMs: SAFETY_POLL_MS, refreshKey: version };
  const teams = useAsync(loadTeams, refresh);
  const step = useAsync(loadStep, refresh);
  const action = useAction();
  const [timerMinutes, setTimerMinutes] = useState(10);

  const teamList = teams.data ?? [];
  const lobby = game.status === "lobby";
  const running = game.status === "running";

  const reloadAll = () => {
    reloadSession();
    teams.reload();
    step.reload();
  };

  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    reloadAll();
  };

  return (
    <section>
      <header className="session-head">
        <div>
          <h1>{game.name}</h1>
          <span className={`status status-${game.status}`}>{game.status}</span>
          <span className="chip">{game.total_days} days</span>
          {game.wip_limits_enabled ? <span className="chip">WIP limits on</span> : null}
          {game.paused ? <span className="chip chip-paused">Paused</span> : null}
        </div>
        <div className="join-ticket">
          <span>Join code</span>
          <code className="join-code">{game.join_code}</code>
        </div>
      </header>

      <div className="panel control-bar">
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
          // The limits can be switched on and off on any day; a team's Round 2 starts at its
          // day when they were first switched on.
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
        {lobby ? (
          <DaysSetting
            key={game.total_days}
            sessionId={game.id}
            totalDays={game.total_days}
            onSaved={reloadSession}
          />
        ) : null}
        {lobby && teamList.length === 0 ? (
          <p className="card-meta">Add at least one team to start.</p>
        ) : null}
      </div>

      <div className="grid-two">
        <TeamsPanel
          sessionId={game.id}
          teams={teamList}
          status={game.status}
          totalDays={game.total_days}
          paused={game.paused}
          onChanged={reloadAll}
        />
        <EventsPanel
          sessionId={game.id}
          teams={teamList}
          running={running}
          aiFreeText={game.ai_free_text}
          version={version}
          onChange={() => {
            step.reload();
            teams.reload();
          }}
        />
      </div>

      {lobby ? <CardsEditor sessionId={game.id} version={version} /> : null}
      {running ? <AddCardForm sessionId={game.id} teams={teamList} /> : null}

      {!lobby ? <DashboardPanel sessionId={game.id} version={version} /> : null}

      <ParticipantsPanel
        sessionId={game.id}
        teams={teamList}
        canAssign={game.status !== "finished"}
        lobby={lobby}
        version={version}
      />

      <AssistantPanel
        sessionId={game.id}
        status={game.status}
        teams={teamList}
        aiFreeText={game.ai_free_text}
        onSessionChanged={reloadSession}
      />

      {!lobby ? (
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
