import { useState, type FormEvent } from "react";

import { useAction } from "../hooks/useAction";
import { api } from "../services/api";
import { ErrorBanner } from "./ErrorBanner";
import { FormField } from "./FormField";

const URL_MAX = 500;
const HTTPS_URL = /^https:\/\/\S+$/;

/** Why a whiteboard link cannot be saved, or undefined when it can (https only). */
export function boardUrlProblem(value: string): string | undefined {
  const text = value.trim();
  if (text === "") {
    return "Enter the link";
  }
  if (text.length > URL_MAX) {
    return `Use at most ${URL_MAX} characters`;
  }
  return HTTPS_URL.test(text) ? undefined : "Enter a link that starts with https://";
}

/** The whiteboard a team builds on: its own link, else the shared one (null: none). */
export function teamBoardUrl(
  team: { board_url: string | null } | undefined,
  shared: string | null,
) {
  return team?.board_url ?? shared;
}

/** The team whiteboard, opened in a new tab; nothing when no https link is set. */
export function BoardLink({
  url,
  label = "Open the team whiteboard",
  className = "button board-link",
}: {
  url: string | null;
  label?: string;
  className?: string;
}) {
  if (url === null || !HTTPS_URL.test(url)) {
    return null;
  }
  return (
    <a className={className} href={url} target="_blank" rel="noopener noreferrer">
      {label}
    </a>
  );
}

/**
 * The link to the online whiteboard where the teams build (Q9): the platform keeps the plan, the
 * timer, the review and the velocity; the LEGO building happens on the board. https only. Each
 * team can have its own link (Teams and capacity); this shared link is the fallback for the
 * teams without one.
 */
export function BoardLinkPanel({
  sessionId,
  boardUrl,
  onChanged,
}: {
  sessionId: string;
  boardUrl: string | null;
  onChanged: () => void;
}) {
  const action = useAction();
  const [value, setValue] = useState(boardUrl ?? "");
  const [error, setError] = useState<string | undefined>();

  const save = async (url: string | null) => {
    const result = await action.run(() => api.setBoardUrl(sessionId, url));
    if (result !== undefined) {
      setValue(url ?? "");
      onChanged();
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const problem = boardUrlProblem(value);
    setError(problem);
    if (problem === undefined) {
      void save(value.trim());
    }
  };

  return (
    <section className="panel" aria-labelledby="board-link-title">
      <h2 id="board-link-title">Shared whiteboard (fallback)</h2>
      <p className="hint">
        The teams build on an online whiteboard (for example Miro). A team without its own link (set
        in Teams and capacity) sees this one.
      </p>
      <form className="inline-form" onSubmit={handleSubmit} noValidate>
        <FormField
          label="Whiteboard link"
          type="url"
          placeholder="https://"
          maxLength={URL_MAX}
          value={value}
          error={error}
          onChange={(event) => setValue(event.target.value)}
        />
        <button type="submit" disabled={action.busy}>
          Save link
        </button>
        {boardUrl !== null ? (
          <button
            type="button"
            className="secondary"
            disabled={action.busy}
            onClick={() => void save(null)}
          >
            Remove link
          </button>
        ) : null}
      </form>
      <BoardLink url={boardUrl} />
      <ErrorBanner error={action.error} />
    </section>
  );
}
