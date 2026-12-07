import { useCallback } from "react";

import { BacklogEditor } from "../components/BacklogEditor";
import { BoardLinkPanel } from "../components/BoardLinkPanel";
import { ErrorBanner } from "../components/ErrorBanner";
import { LoadingState } from "../components/LoadingState";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import { ScrumPhaseBar } from "../components/ScrumPhaseBar";
import { ScrumTeamsPanel } from "../components/ScrumTeamsPanel";
import { SprintPlanningPanel } from "../components/SprintPlanningPanel";
import { SprintReviewPanel } from "../components/SprintReviewPanel";
import { SurveyPanel } from "../components/SurveyPanel";
import { VelocityPanel } from "../components/VelocityPanel";
import { SAFETY_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { nextStepLabel } from "../scrum";
import { api } from "../services/api";
import type { GameSession, ScrumState, Team } from "../types/api";

/** What still stops the start of a LegoScrum game (UC-03 preconditions). */
export function startProblems(state: ScrumState): string[] {
  const problems: string[] = [];
  if (state.teams.length === 0) {
    problems.push("Add at least one team.");
  }
  if (state.teams.some((team) => team.capacity === null)) {
    problems.push("Give every team a capacity.");
  }
  if (state.backlog.length === 0) {
    problems.push("Write the product backlog.");
  }
  return problems;
}

/**
 * The facilitator's page of a LegoScrum session (US-26, US-29-31, UC-03). She is the Product
 * Owner: she writes the product backlog, sets the team capacities, plans each sprint, runs the
 * phases with their timers and reviews the items; the velocity follows from her review. The
 * teams build on their whiteboard (Q9), so there are no boards, dice or events here.
 */
export function ScrumSessionView({
  game,
  version,
  onSessionChanged,
}: {
  game: GameSession;
  version: string | null;
  onSessionChanged: () => void;
}) {
  const loadScrum = useCallback(
    (signal: AbortSignal) => api.scrumState(game.id, signal),
    [game.id],
  );
  const scrum = useAsync(loadScrum, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const action = useAction();
  const state = scrum.data;

  if (state === null) {
    return scrum.error !== null ? (
      <ErrorBanner error={scrum.error} />
    ) : (
      <LoadingState label="Loading the sprint…" />
    );
  }

  const reload = () => {
    void scrum.reload();
  };
  const run = async (work: () => Promise<unknown>) => {
    await action.run(work);
    reload();
    onSessionChanged();
  };

  const lobby = state.status === "lobby";
  const running = state.status === "running";
  const finished = state.status === "finished";
  const sprint = state.current_sprint ?? 1;
  const problems = lobby ? startProblems(state) : [];
  const teams: Team[] = state.teams.map((team) => ({
    id: team.team_id,
    session_id: game.id,
    name: team.team_name,
  }));

  return (
    <section>
      <header className="session-head">
        <div>
          <h1>{game.name}</h1>
          <span className={`status status-${state.status}`}>{state.status}</span>
          <span className="chip">LegoScrum</span>
          {state.paused ? <span className="chip chip-paused">Paused</span> : null}
        </div>
        <div className="join-ticket">
          <span>Join code</span>
          <code className="join-code">{game.join_code}</code>
        </div>
      </header>

      <div className="panel control-bar">
        <ScrumPhaseBar state={state} />
        {lobby ? (
          <button
            type="button"
            disabled={action.busy || problems.length > 0}
            onClick={() => void run(() => api.startScrum(game.id))}
          >
            Start sprint 1
          </button>
        ) : null}
        {running ? (
          <button
            type="button"
            disabled={action.busy}
            onClick={() => void run(() => api.nextPhase(game.id))}
          >
            {nextStepLabel(state)}
          </button>
        ) : null}
        {running ? (
          <button
            type="button"
            className="secondary"
            disabled={action.busy}
            onClick={() => void run(() => api.pause(game.id, !state.paused))}
          >
            {state.paused ? "Resume the game" : "Pause the game"}
          </button>
        ) : null}
        {running && state.phase_minutes !== null ? (
          <button
            type="button"
            className="secondary"
            disabled={action.busy}
            onClick={() => void run(() => api.setTimer(game.id, state.phase_minutes ?? 1))}
          >
            Restart the phase timer
          </button>
        ) : null}
        <ErrorBanner error={action.error} />
        {problems.length > 0 ? (
          <ul className="start-checklist" aria-label="Before the start">
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        ) : null}
        {finished ? (
          <p className="card-meta">
            The game is over. Compare the velocities of the sprints with the teams.
          </p>
        ) : null}
      </div>

      <div className="grid-two">
        <ScrumTeamsPanel
          sessionId={game.id}
          teams={state.teams}
          canAdd={lobby}
          canEdit={!finished}
          onChanged={reload}
        />
        <BoardLinkPanel sessionId={game.id} boardUrl={state.board_url} onChanged={reload} />
      </div>

      <ParticipantsPanel
        sessionId={game.id}
        teams={teams}
        canAssign={!finished}
        lobby={lobby}
        version={version}
      />

      {running && (state.phase === "planning" || state.phase === "sprinting") ? (
        <SprintPlanningPanel
          sprint={sprint}
          backlog={state.backlog}
          teams={state.teams}
          editable={state.phase === "planning"}
          onChanged={reload}
        />
      ) : null}

      {running && (state.phase === "review" || state.phase === "retrospective") ? (
        <SprintReviewPanel
          sessionId={game.id}
          sprint={sprint}
          teams={state.teams}
          boardUrl={state.board_url}
          editable={state.phase === "review"}
          onChanged={reload}
        />
      ) : null}

      {!lobby ? <VelocityPanel state={state} /> : null}

      <BacklogEditor
        sessionId={game.id}
        backlog={state.backlog}
        teams={state.teams}
        editable={lobby || (running && state.phase === "planning")}
        onChanged={reload}
      />

      <SurveyPanel sessionId={game.id} version={version} topic="Scrum" />
    </section>
  );
}
