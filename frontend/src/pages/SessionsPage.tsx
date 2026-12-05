import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ErrorBanner } from "../components/ErrorBanner";
import { FormField } from "../components/FormField";
import { LoadingState } from "../components/LoadingState";
import { SortableTable, type Column } from "../components/SortableTable";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { CycleTimeDefinition, GameSession, LeadTimeConvention } from "../types/api";
import { filterRows } from "../utils/table";
import { validateName } from "../utils/validation";

const COLUMNS: Column<GameSession>[] = [
  {
    key: "name",
    header: "Session",
    render: (row) => <Link to={`/sessions/${row.id}`}>{row.name}</Link>,
    sortValue: (row) => row.name,
  },
  { key: "code", header: "Join code", render: (row) => <code>{row.join_code}</code> },
  {
    key: "status",
    header: "Status",
    render: (row) => row.status,
    sortValue: (row) => row.status,
  },
  {
    key: "day",
    header: "Day",
    render: (row) => row.current_day,
    sortValue: (row) => row.current_day,
  },
];

export function SessionsPage() {
  const load = useCallback((signal: AbortSignal) => api.listSessions(signal), []);
  const sessions = useAsync(load);
  const action = useAction();
  const [name, setName] = useState("");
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
    const penaltyValue = Number(penalty);
    const penaltyProblem =
      penalty.trim() === "" || !Number.isFinite(penaltyValue) || penaltyValue < 0
        ? "Enter 0 or more"
        : penaltyValue > 10000
          ? "Enter at most 10000"
          : undefined;
    setPenaltyError(penaltyProblem);
    if (problem !== undefined || penaltyProblem !== undefined) {
      return;
    }
    const created = await action.run(() =>
      api.createSession(name.trim(), {
        lead_time_convention: leadTime,
        cycle_time_definition: cycleTime,
        emergency_penalty: penaltyValue,
        dev_bonus_capped: bonusCapped,
        ai_free_text: aiFreeText,
      }),
    );
    if (created !== undefined) {
      setName("");
      sessions.reload();
    }
  };

  const rows = filterRows(
    (sessions.data ?? []).filter((row) => status === "all" || row.status === status),
    query,
    (row) => `${row.name} ${row.join_code}`,
  );

  return (
    <section>
      <h1>Your sessions</h1>
      <form className="inline-form" onSubmit={handleCreate} noValidate>
        <FormField
          label="New session name"
          value={name}
          error={nameError}
          onChange={(event) => setName(event.target.value)}
        />
        <button type="submit" disabled={action.busy}>
          Create session
        </button>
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
      </form>
      <ErrorBanner error={action.error} />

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
          emptyText="No sessions yet. Create the first one above."
        />
      ) : null}
    </section>
  );
}
