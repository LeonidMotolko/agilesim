import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ErrorBanner } from "../components/ErrorBanner";
import { FormField } from "../components/FormField";
import { LoadingState } from "../components/LoadingState";
import { SortableTable, type Column } from "../components/SortableTable";
import {
  GAME_DAYS,
  MAX_DAYS,
  MAX_RETRO_MINUTES,
  MIN_DAYS,
  RETRO_AFTER_DAY,
  RETRO_MINUTES,
} from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { DEFAULT_SPRINTS, MAX_SPRINTS } from "../scrum";
import type {
  CycleTimeDefinition,
  GameSession,
  LeadTimeConvention,
  SessionTemplate,
} from "../types/api";
import { filterRows } from "../utils/table";
import {
  validateDays,
  validateName,
  validateRetroDay,
  validateRetroMinutes,
} from "../utils/validation";

const COLUMNS: Column<GameSession>[] = [
  {
    key: "name",
    header: "Session",
    render: (row) => <Link to={`/sessions/${row.id}`}>{row.name}</Link>,
    sortValue: (row) => row.name,
  },
  { key: "code", header: "Join code", render: (row) => <code>{row.join_code}</code> },
  {
    key: "game",
    header: "Game",
    render: (row) => (row.kind === "scrum" ? "LegoScrum" : "Startup Flow"),
    sortValue: (row) => row.kind,
  },
  {
    key: "status",
    header: "Status",
    render: (row) => row.status,
    sortValue: (row) => row.status,
  },
  {
    key: "day",
    header: "Day / sprint",
    render: (row) =>
      row.kind === "scrum"
        ? `Sprint ${row.current_sprint ?? 0} of ${row.sprint_count ?? DEFAULT_SPRINTS}`
        : `Day ${row.current_day} of ${row.total_days}`,
    sortValue: (row) => (row.kind === "scrum" ? (row.current_sprint ?? 0) : row.current_day),
  },
];

export function SessionsPage() {
  const load = useCallback((signal: AbortSignal) => api.listSessions(signal), []);
  const sessions = useAsync(load);
  const action = useAction();
  const [name, setName] = useState("");
  const [template, setTemplate] = useState<SessionTemplate>("startup_flow");
  const [sprints, setSprints] = useState(String(DEFAULT_SPRINTS));
  const [sprintsError, setSprintsError] = useState<string | undefined>();
  const [days, setDays] = useState(String(GAME_DAYS));
  const [daysError, setDaysError] = useState<string | undefined>();
  const [retroDay, setRetroDay] = useState(String(RETRO_AFTER_DAY));
  const [retroDayError, setRetroDayError] = useState<string | undefined>();
  const [retroMinutes, setRetroMinutes] = useState(String(RETRO_MINUTES));
  const [retroMinutesError, setRetroMinutesError] = useState<string | undefined>();
  const [leadTime, setLeadTime] = useState<LeadTimeConvention>("difference");
  const [cycleTime, setCycleTime] = useState<CycleTimeDefinition>("active");
  const [penalty, setPenalty] = useState("0");
  const [bonusCapped, setBonusCapped] = useState(false);
  const [aiFreeText, setAiFreeText] = useState(false);
  const [penaltyError, setPenaltyError] = useState<string | undefined>();
  const [nameError, setNameError] = useState<string | undefined>();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    const problem = validateName(name, "session name");
    setNameError(problem);
    const scrum = template === "legoscrum";
    const penaltyValue = Number(penalty);
    const penaltyProblem = scrum
      ? undefined
      : penalty.trim() === "" || !Number.isFinite(penaltyValue) || penaltyValue < 0
        ? "Enter 0 or more"
        : penaltyValue > 10000
          ? "Enter at most 10000"
          : undefined;
    setPenaltyError(penaltyProblem);
    const sprintCount = Number(sprints);
    const sprintsProblem =
      scrum && (!Number.isInteger(sprintCount) || sprintCount < 1 || sprintCount > MAX_SPRINTS)
        ? `Enter 1 to ${MAX_SPRINTS} sprints`
        : undefined;
    setSprintsError(sprintsProblem);
    const totalDays = Number(days);
    const daysProblem = scrum ? undefined : validateDays(days);
    setDaysError(daysProblem);
    const retroDayProblem = scrum ? undefined : validateRetroDay(retroDay);
    setRetroDayError(retroDayProblem);
    const retroMinutesProblem = scrum ? undefined : validateRetroMinutes(retroMinutes);
    setRetroMinutesError(retroMinutesProblem);
    if (
      problem !== undefined ||
      penaltyProblem !== undefined ||
      sprintsProblem !== undefined ||
      daysProblem !== undefined ||
      retroDayProblem !== undefined ||
      retroMinutesProblem !== undefined
    ) {
      return;
    }
    const created = await action.run(() =>
      api.createSession(
        name.trim(),
        scrum
          ? { template: "legoscrum", sprint_count: sprintCount }
          : {
              total_days: totalDays,
              retro_after_day: retroDay.trim() === "" ? null : Number(retroDay),
              retro_minutes: Number(retroMinutes),
              lead_time_convention: leadTime,
              cycle_time_definition: cycleTime,
              emergency_penalty: penaltyValue,
              dev_bonus_capped: bonusCapped,
              ai_free_text: aiFreeText,
            },
      ),
    );
    if (created !== undefined) {
      setName("");
      sessions.reload();
    }
  };

  // The same rule as on the Retrospective section of a session.
  const noRetroByItself =
    retroDay.trim() !== "" && days.trim() !== "" && Number(retroDay) >= Number(days);

  const rows = filterRows(
    (sessions.data ?? []).filter((row) => status === "all" || row.status === status),
    query,
    (row) => `${row.name} ${row.join_code}`,
  );

  return (
    <section className="sessions-page">
      <h1>Your sessions</h1>
      <section className="panel new-session" aria-labelledby="new-session-title">
        <h2 id="new-session-title">New session</h2>
        <form className="new-session-form" onSubmit={handleCreate} noValidate>
          <FormField
            label="New session name"
            value={name}
            error={nameError}
            onChange={(event) => setName(event.target.value)}
          />
          <div className="field">
            <label htmlFor="session-template">Game</label>
            <select
              id="session-template"
              value={template}
              onChange={(event) => setTemplate(event.target.value as SessionTemplate)}
            >
              <option value="startup_flow">Startup Flow (Kanban)</option>
              <option value="legoscrum">LegoScrum (Scrum)</option>
            </select>
          </div>
          {template === "legoscrum" ? (
            <FormField
              label="Sprints"
              id="sprint-count"
              type="number"
              min={1}
              max={MAX_SPRINTS}
              step={1}
              value={sprints}
              error={sprintsError}
              onChange={(event) => setSprints(event.target.value)}
            />
          ) : null}
          {template === "startup_flow" ? (
            <FormField
              label="Days"
              id="total-days"
              type="number"
              min={MIN_DAYS}
              max={MAX_DAYS}
              step={1}
              value={days}
              error={daysError}
              onChange={(event) => setDays(event.target.value)}
            />
          ) : null}
          {template === "startup_flow" ? (
            <FormField
              label="Retrospective after day"
              id="new-retro-after-day"
              type="number"
              min={MIN_DAYS}
              max={MAX_DAYS}
              step={1}
              placeholder="by hand"
              value={retroDay}
              error={retroDayError}
              onChange={(event) => setRetroDay(event.target.value)}
            />
          ) : null}
          {template === "startup_flow" ? (
            <FormField
              label="Retrospective minutes"
              id="new-retro-minutes"
              type="number"
              min={1}
              max={MAX_RETRO_MINUTES}
              step={1}
              value={retroMinutes}
              error={retroMinutesError}
              onChange={(event) => setRetroMinutes(event.target.value)}
            />
          ) : null}
          {template === "legoscrum" ? (
            <p className="hint session-template-hint">
              Simplified LegoScrum: you are the Product Owner. Each sprint has planning (3 min),
              sprinting (8), review (5) and a retrospective (4); the last sprint (of 3 or more) is
              longer. The teams build on an online whiteboard.
            </p>
          ) : null}
          {template === "startup_flow" && noRetroByItself ? (
            <p className="hint">
              With {days} days no retrospective starts by itself after day {retroDay}: the last day
              ends the game. Choose an earlier day, or start it by hand.
            </p>
          ) : null}
          {template === "startup_flow" ? (
            <details className="session-settings">
              <summary>Game settings</summary>
              <div className="session-settings-fields">
                <div className="field">
                  <label htmlFor="lead-time-convention">Lead Time</label>
                  <select
                    id="lead-time-convention"
                    value={leadTime}
                    onChange={(event) => setLeadTime(event.target.value as LeadTimeConvention)}
                  >
                    <option value="difference">Done day minus pull day</option>
                    <option value="inclusive">Count the pull day too (+1)</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="cycle-time-definition">Cycle Time</label>
                  <select
                    id="cycle-time-definition"
                    value={cycleTime}
                    onChange={(event) => setCycleTime(event.target.value as CycleTimeDefinition)}
                  >
                    <option value="active">Without days waiting in Ready</option>
                    <option value="elapsed">Same as Lead Time</option>
                  </select>
                </div>
                <FormField
                  label="Emergency penalty ($)"
                  id="emergency-penalty"
                  type="number"
                  min={0}
                  max={10000}
                  step={1}
                  value={penalty}
                  error={penaltyError}
                  onChange={(event) => setPenalty(event.target.value)}
                />
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={bonusCapped}
                    onChange={(event) => setBonusCapped(event.target.checked)}
                  />
                  Cap the refactoring bonus at 6
                </label>
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={aiFreeText}
                    onChange={(event) => setAiFreeText(event.target.checked)}
                  />
                  Send my typed text to the AI
                </label>
              </div>
            </details>
          ) : null}
          <button type="submit" disabled={action.busy}>
            Create session
          </button>
        </form>
        <ErrorBanner error={action.error} />
      </section>

      <section className="panel session-list" aria-labelledby="session-list-title">
        <h2 id="session-list-title">Sessions</h2>
        <div className="filters">
          <FormField
            label="Search"
            value={query}
            placeholder="Name or join code"
            onChange={(event) => setQuery(event.target.value)}
          />
          <div className="field">
            <label htmlFor="status-filter">Status</label>
            <select
              id="status-filter"
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="all">All</option>
              <option value="lobby">Lobby</option>
              <option value="running">Running</option>
              <option value="finished">Finished</option>
            </select>
          </div>
        </div>

        {sessions.loading && sessions.data === null ? (
          <LoadingState label="Loading sessions…" />
        ) : null}
        <ErrorBanner error={sessions.error} />
        {sessions.data !== null ? (
          <SortableTable
            columns={COLUMNS}
            rows={rows}
            rowKey={(row) => row.id}
            emptyText="No sessions yet. Create the first one."
          />
        ) : null}
      </section>
    </section>
  );
}
