import { useCallback, useState } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { saveFile } from "../services/http";
import type { TeamResult } from "../types/api";
import { filterRows } from "../utils/table";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";
import { LoadingState } from "./LoadingState";
import { SortableTable, type Column } from "./SortableTable";

export const RESULT_COLUMNS: Column<TeamResult>[] = [
  {
    key: "rank",
    header: "Rank",
    render: (row) => <span className={`rank rank-${row.money_rank}`}>{row.money_rank}</span>,
    sortValue: (row) => row.money_rank,
  },
  {
    key: "team",
    header: "Team",
    render: (row) => row.team_name,
    sortValue: (row) => row.team_name,
  },
  {
    key: "done",
    header: "Cards done",
    render: (row) => row.done_cards,
    sortValue: (row) => row.done_cards,
  },
  {
    key: "money",
    header: "Money earned",
    render: (row) =>
      row.money_earned < 0 ? `-$${Math.abs(row.money_earned)}` : `$${row.money_earned}`,
    sortValue: (row) => row.money_earned,
  },
  {
    key: "lead",
    header: "Avg Lead Time (days)",
    render: (row) => row.avg_lead_time_days ?? "–",
    sortValue: (row) => row.avg_lead_time_days,
  },
  {
    key: "roi",
    header: "Money per point",
    render: (row) => (row.roi === null ? "–" : `$${row.roi.toFixed(2)}`),
    sortValue: (row) => row.roi,
  },
  {
    key: "cycle",
    header: "Avg Cycle Time (days)",
    render: (row) => row.avg_cycle_time_days ?? "–",
    sortValue: (row) => row.avg_cycle_time_days,
  },
];

/** Shown only when a team ended the game with the emergency card still open (US-13 AC2). */
export const EMERGENCY_COLUMN: Column<TeamResult> = {
  key: "emergency",
  header: "Emergency",
  render: (row) =>
    row.emergency_unresolved
      ? `Unresolved${row.penalty > 0 ? `: −$${row.penalty}` : ""}`
      : "Resolved",
  sortValue: (row) => row.penalty,
};

/** Downloads of the game log (US-18), under Settings since the sidebar (13 December). */
export function LogExport({ sessionId }: { sessionId: string }) {
  const exporting = useAction();

  const exportLog = (kind: "xlsx" | "csv") =>
    void exporting.run(async () => saveFile(await api.exportLog(sessionId, kind)));

  return (
    <>
      <div className="export-actions">
        <span>Download the log:</span>
        <button
          type="button"
          className="secondary"
          disabled={exporting.busy}
          onClick={() => exportLog("xlsx")}
        >
          XLSX (a sheet per team)
        </button>
        <button
          type="button"
          className="secondary"
          disabled={exporting.busy}
          onClick={() => exportLog("csv")}
        >
          CSV (every move)
        </button>
        <button
          type="button"
          className="secondary"
          disabled={exporting.busy}
          onClick={() =>
            void exporting.run(async () => saveFile(await api.exportRefused(sessionId)))
          }
        >
          CSV (refused actions)
        </button>
      </div>
      <ErrorBanner error={exporting.error} />
    </>
  );
}

export function ResultsPanel({
  sessionId,
  version,
}: {
  sessionId: string;
  /** The version of the session: the results are fetched again when it changes. */
  version?: string | null;
}) {
  const load = useCallback((signal: AbortSignal) => api.results(sessionId, signal), [sessionId]);
  const results = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const [query, setQuery] = useState("");

  const rows = filterRows(results.data ?? [], query, (row) => row.team_name);
  const unresolved = (results.data ?? []).filter((row) => row.emergency_unresolved);
  const columns = unresolved.length > 0 ? [...RESULT_COLUMNS, EMERGENCY_COLUMN] : RESULT_COLUMNS;

  return (
    <section className="panel">
      <h2>Results</h2>
      <FormField
        label="Find a team"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {results.loading && results.data === null ? <LoadingState label="Loading results…" /> : null}
      <ErrorBanner error={results.error} />
      {unresolved.length > 0 ? (
        <p className="banner banner-warning" role="status">
          The emergency card was still open after the last day for{" "}
          {unresolved.map((row) => row.team_name).join(", ")}
          {unresolved.some((row) => row.penalty > 0)
            ? ": the penalty is taken off their money."
            : "."}
        </p>
      ) : null}
      {results.data !== null ? (
        <SortableTable
          columns={columns}
          rows={rows}
          rowKey={(row) => row.team_id}
          emptyText="No teams match."
          initialSort={{ key: "rank", direction: "asc" }}
        />
      ) : null}
    </section>
  );
}
