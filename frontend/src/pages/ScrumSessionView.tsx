import { useCallback } from "react";

import { BacklogEditor } from "../components/BacklogEditor";
import { BoardLinkPanel } from "../components/BoardLinkPanel";
import { ErrorBanner } from "../components/ErrorBanner";
import { LiveIndicator } from "../components/LiveIndicator";
import { LoadingState } from "../components/LoadingState";
import { ParticipantsPanel } from "../components/ParticipantsPanel";
import { ScrumPhaseBar } from "../components/ScrumPhaseBar";
import { ScrumTeamsPanel } from "../components/ScrumTeamsPanel";
import {
  SectionLayout,
  SectionPlaceholder,
  useSection,
  type SectionBadge,
  type SectionItem,
} from "../components/SectionLayout";
import { SprintPlanningPanel } from "../components/SprintPlanningPanel";
import { SprintReviewPanel } from "../components/SprintReviewPanel";
import { SurveyPanel } from "../components/SurveyPanel";
import { VelocityPanel } from "../components/VelocityPanel";
import { SAFETY_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import type { LiveStatus } from "../hooks/useVersion";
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
 * Teams outside the 4 to 6 players of the scenario (US-26). A hint, not a stop: a class does not
 * always divide well, and the facilitator decides.
 */
export function teamSizeHints(state: ScrumState): string[] {
  return state.teams
    .filter((team) => team.members !== undefined && (team.members < 4 || team.members > 6))
    .map((team) => {
      const count = team.members === 1 ? "1 player" : `${team.members} players`;
      return `${team.team_name} has ${count}; the scenario asks for 4 to 6.`;
    });
}

/** The sections of the facilitator's LegoScrum page (the sidebar of 13 December). */
export const SCRUM_SECTIONS = ["overview", "teams", "sprint", "backlog", "participants"] as const;
export type ScrumSection = (typeof SCRUM_SECTIONS)[number];

const SECTION_LABELS: Record<ScrumSection, string> = {
  overview: "Overview",
  teams: "Teams",
  sprint: "Sprint",
  backlog: "Backlog",
  participants: "Participants",
};

/**
 * The facilitator's page of a LegoScrum session (US-26, US-29-31, UC-03). She is the Product
 * Owner: she writes the product backlog, sets the team capacities, plans each sprint, runs the
 * phases with their timers and reviews the items; the velocity follows from her review. The
 * teams build on their whiteboard (Q9), so there are no boards, dice or events here.
 */
export function ScrumSessionView({
  game,
  version,
  live = "off",
  onSessionChanged,
}: {
  game: GameSession;
  /** The session's version from SessionPage, which follows the live stream (no polling here). */
  version: string | null;
  /** The state of SessionPage's live stream, for the indicator in the status bar. */
  live?: LiveStatus;
  onSessionChanged: () => void;
}) {
  const loadScrum = useCallback(
    (signal: AbortSignal) => api.scrumState(game.id, signal),
    [game.id],
  );
  const scrum = useAsync(loadScrum, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const action = useAction();
  const section = useSection(SCRUM_SECTIONS, "overview");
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
  const sizeHints = teamSizeHints(state);
  const teams: Team[] = state.teams.map((team) => ({
    id: team.team_id,
    session_id: game.id,
    name: team.team_name,
  }));
  const planning = running && (state.phase === "planning" || state.phase === "sprinting");
  const reviewing = running && (state.phase === "review" || state.phase === "retrospective");

  const noCapacity = finished ? 0 : state.teams.filter((team) => team.capacity === null).length;
  const badges: Partial<Record<ScrumSection, SectionBadge | null>> = {
    teams:
      noCapacity > 0
        ? {
            text: String(noCapacity),
            label:
              noCapacity === 1 ? "1 team needs a capacity" : `${noCapacity} teams need a capacity`,
          }
        : null,
    backlog:
      lobby && state.backlog.length === 0
        ? { text: "Empty", label: "the product backlog is empty" }
        : null,
  };
  const items: SectionItem<ScrumSection>[] = SCRUM_SECTIONS.map((id) => ({
    id,
    label: SECTION_LABELS[id],
    badge: badges[id] ?? null,
  }));

  const top = (
    <header className="session-head status-bar">
      <div className="status-bar-title">
        <h1>{game.name}</h1>
        <div className="status-line">
          <p className="session-chips" aria-live="polite">
            <span className={`status status-${state.status}`}>{state.status}</span>
            <span className="chip">LegoScrum</span>
            {state.paused ? <span className="chip chip-paused">Paused</span> : null}
          </p>
          <LiveIndicator status={live} />
        </div>
      </div>
      <ScrumPhaseBar state={state} />
      <div className={`join-ticket${lobby ? "" : " join-ticket-small"}`}>
        <span>Join code</span>
        <code className="join-code">{game.join_code}</code>
      </div>
    </header>
  );

  return (
    <SectionLayout items={items} active={section} top={top}>
      {section === "overview" ? (
        <section className="panel overview" aria-labelledby="overview-title">
          <h2 id="overview-title">Overview</h2>
          <div className="control-bar">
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
          </div>
          <ErrorBanner error={action.error} />
          {problems.length > 0 ? (
            <ul className="start-checklist" aria-label="Before the start">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          ) : null}
          {lobby && sizeHints.length > 0 ? (
            <div className="banner banner-warning">
              <p>Check the size of the teams before you start:</p>
              <ul>
                {sizeHints.map((hint) => (
                  <li key={hint}>{hint}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {finished ? (
            <p className="card-meta">
              The game is over. Compare the velocities of the sprints with the teams.
            </p>
          ) : null}
        </section>
      ) : null}

      {section === "teams" ? (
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
      ) : null}

      {section === "sprint" ? (
        <>
          {planning ? (
            <SprintPlanningPanel
              sprint={sprint}
              backlog={state.backlog}
              teams={state.teams}
              editable={state.phase === "planning"}
              onChanged={reload}
            />
          ) : null}
          {reviewing ? (
            <SprintReviewPanel
              sessionId={game.id}
              sprint={sprint}
              teams={state.teams}
              boardUrl={state.board_url}
              editable={state.phase === "review"}
              onChanged={reload}
            />
          ) : null}
          {lobby ? (
            <SectionPlaceholder title="Sprint">
              Sprint 1 starts with its planning once the teams and the backlog are ready.
            </SectionPlaceholder>
          ) : (
            <VelocityPanel state={state} />
          )}
        </>
      ) : null}

      {section === "backlog" ? (
        <BacklogEditor
          sessionId={game.id}
          backlog={state.backlog}
          teams={state.teams}
          editable={lobby || (running && state.phase === "planning")}
          onChanged={reload}
        />
      ) : null}

      {section === "participants" ? (
        <>
          <ParticipantsPanel
            sessionId={game.id}
            teams={teams}
            canAssign={!finished}
            lobby={lobby}
            version={version}
          />
          <SurveyPanel sessionId={game.id} version={version} topic="Scrum" />
        </>
      ) : null}
    </SectionLayout>
  );
}
