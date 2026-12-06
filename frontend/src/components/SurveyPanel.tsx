import { useCallback } from "react";

import { SAFETY_POLL_MS } from "../constants";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { saveFile } from "../services/http";
import { ErrorBanner } from "./ErrorBanner";
import { LoadingState } from "./LoadingState";

function mean(value: number | null): string {
  return value === null ? "–" : value.toFixed(2);
}

/**
 * The confidence survey of the pilot (US-25): every player's answer before and after the game
 * under their display name, the number of paired answers and the two means, and a CSV file.
 */
export function SurveyPanel({
  sessionId,
  version,
  topic = "Kanban",
}: {
  sessionId: string;
  /** What the question asks about: Kanban (Startup Flow) or Scrum (LegoScrum). */
  topic?: string;
  /** The version of the session: the answers are fetched again when it changes. */
  version?: string | null;
}) {
  const load = useCallback(
    (signal: AbortSignal) => api.surveyResults(sessionId, signal),
    [sessionId],
  );
  const survey = useAsync(load, { pollMs: SAFETY_POLL_MS, refreshKey: version });
  const exporting = useAction();
  const data = survey.data;

  const download = () =>
    void exporting.run(async () => saveFile(await api.exportSurvey(sessionId)));

  return (
    <section className="panel" aria-labelledby="survey-results-title">
      <h2 id="survey-results-title">Confidence survey</h2>
      <p className="hint">
        “How confident are you in {topic}?” from 1 to 5: players answer before the end of the game
        and again after it.
      </p>
      {survey.loading && data === null ? <LoadingState label="Loading the answers…" /> : null}
      <ErrorBanner error={survey.error} />
      {data !== null ? (
        <>
          <p className="survey-summary">
            Paired answers: <strong>{data.paired}</strong>. Mean before:{" "}
            <strong>{mean(data.mean_pre)}</strong>, after: <strong>{mean(data.mean_post)}</strong>.
          </p>
          {data.answers.length === 0 ? (
            <p>No answers yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Player</th>
                    <th scope="col">Before</th>
                    <th scope="col">After</th>
                  </tr>
                </thead>
                <tbody>
                  {data.answers.map((row, index) => (
                    <tr key={`${row.display_name}-${index}`}>
                      <th scope="row">{row.display_name}</th>
                      <td>{row.pre ?? "–"}</td>
                      <td>{row.post ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <button type="button" className="secondary" disabled={exporting.busy} onClick={download}>
            Download the answers (CSV)
          </button>
        </>
      ) : null}
      <ErrorBanner error={exporting.error} />
    </section>
  );
}
