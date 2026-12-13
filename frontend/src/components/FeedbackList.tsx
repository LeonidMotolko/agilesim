import { useCallback } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { TeamFeedback } from "../types/api";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";

/** "14:32": the local time of the day, 24 hours, whatever the browser's language. */
export function clockTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/** "Feedback 2 · day 8 · 14:32": which feedback, the team's day of the draft, when published. */
export function feedbackLabel(item: TeamFeedback): string {
  const parts = [`Feedback ${item.number}`];
  if (item.team_day !== null) {
    parts.push(`day ${item.team_day}`);
  }
  const time = clockTime(item.approved_at ?? item.created_at);
  if (time !== "") {
    parts.push(time);
  }
  return parts.join(" · ");
}

/** Newest first, by the team's feedback number (the server sends them so; this keeps it). */
export function newestFirst(items: TeamFeedback[]): TeamFeedback[] {
  return [...items].sort((a, b) => b.number - a.number);
}

/** The level of the list titles inside a block: one below the heading around the blocks. */
type ListLevel = 3 | 4;

function FeedbackBody({ item, level }: { item: TeamFeedback; level: ListLevel }) {
  const Title = level === 3 ? "h3" : "h4";
  const lists: [string, string[]][] = [
    ["What went well", item.content.went_well],
    ["What to improve", item.content.to_improve],
    ["Experiments for next time", item.content.experiments],
  ];
  return (
    <div className="feedback-body">
      <p>{item.content.summary}</p>
      {lists.map(([title, entries]) =>
        entries.length > 0 ? (
          <div key={title}>
            <Title>{title}</Title>
            <ul>
              {entries.map((entry) => (
                <li key={entry}>{entry}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </div>
  );
}

/**
 * Published retrospective feedback (US-23, feedback of 13 December): every feedback is its own
 * labelled block, newest first. The newest is open; older ones are folded and open on demand,
 * so the mid-game and the final feedback no longer run into each other.
 */
export function FeedbackBlocks({
  items,
  level = 4,
}: {
  items: TeamFeedback[];
  /** 3 under a section's h2 (the player), 4 under a team's h3 (the facilitator's history). */
  level?: ListLevel;
}) {
  return (
    <ol className="feedback-blocks">
      {newestFirst(items).map((item, index) => (
        <li key={item.draft_id}>
          <details className="feedback-block" open={index === 0}>
            <summary>
              <span className="feedback-label">{feedbackLabel(item)}</span>
              {index === 0 ? <span className="feedback-newest">Latest</span> : null}
            </summary>
            <FeedbackBody item={item} level={level} />
          </details>
        </li>
      ))}
    </ol>
  );
}

/**
 * The facilitator's history of what each team was shown (GET /sessions/{id}/feedback), next to
 * the retrospective draft tool, so she sees what she already published and when.
 */
export function FeedbackHistory({
  sessionId,
  version,
}: {
  sessionId: string;
  /** The session's version: a newly approved feedback appears when it changes. */
  version?: string | null;
}) {
  const load = useCallback(
    (signal: AbortSignal) => api.sessionFeedback(sessionId, signal),
    [sessionId],
  );
  const history = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const teams = history.data ?? [];
  const published = teams.filter((team) => team.items.length > 0);

  return (
    <section className="panel feedback-history" aria-labelledby="feedback-history-title">
      <h2 id="feedback-history-title">Published feedback</h2>
      {history.data === null && history.error === null ? (
        <LoadingState label="Loading the published feedback…" />
      ) : null}
      <ErrorBanner error={history.error} />
      {history.data !== null && published.length === 0 ? (
        <p className="muted">
          Nothing published yet. An approved retrospective draft appears here and on the team&apos;s
          page.
        </p>
      ) : null}
      {published.map((team) => (
        <section
          key={team.team_id}
          className="feedback-team"
          aria-labelledby={`feedback-team-${team.team_id}`}
        >
          <h3 id={`feedback-team-${team.team_id}`}>{team.team_name}</h3>
          <FeedbackBlocks items={team.items} />
        </section>
      ))}
    </section>
  );
}
