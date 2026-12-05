import { useCallback, useState } from "react";

import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorBanner } from "../components/ErrorBanner";
import { LoadingState } from "../components/LoadingState";
import { useToast } from "../components/Toasts";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { SessionAdmin } from "../types/api";

function Facilitators() {
  const loadMe = useCallback((signal: AbortSignal) => api.authMe(signal), []);
  const load = useCallback((signal: AbortSignal) => api.adminFacilitators(signal), []);
  const me = useAsync(loadMe);
  const facilitators = useAsync(load);
  const action = useAction();
  const { notify } = useToast();

  const setActive = async (id: string, name: string, active: boolean) => {
    const result = await action.run(() => api.setFacilitatorActive(id, active));
    if (result !== undefined) {
      notify(active ? `${name} can sign in again` : `${name} is switched off`);
    }
    await facilitators.reload();
  };

  return (
    <section className="panel" aria-labelledby="admin-facilitators">
      <h2 id="admin-facilitators">Facilitators</h2>
      <p className="hint">
        A switched-off account can no longer sign in, and its open pages stop working at once.
      </p>
      {facilitators.loading && facilitators.data === null ? <LoadingState /> : null}
      <ErrorBanner error={facilitators.error} />
      <ErrorBanner error={action.error} />
      {facilitators.data !== null ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Sessions</th>
                <th scope="col">Active</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {facilitators.data.map((row) => (
                <tr key={row.id}>
                  <th scope="row">
                    {row.display_name}
                    {row.is_admin ? <span className="chip">admin</span> : null}
                  </th>
                  <td>{row.email}</td>
                  <td>{row.sessions}</td>
                  <td>{row.is_active ? "Yes" : "No"}</td>
                  <td>
                    {me.data?.id === row.id ? (
                      <span className="card-meta">That is you</span>
                    ) : row.is_active ? (
                      <ConfirmButton
                        label="Switch off"
                        question={`Switch off ${row.display_name}?`}
                        busy={action.busy}
                        onConfirm={() => void setActive(row.id, row.display_name, false)}
                      />
                    ) : (
                      <button
                        type="button"
                        className="secondary"
                        disabled={action.busy}
                        onClick={() => void setActive(row.id, row.display_name, true)}
                      >
                        Switch on
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

/** The participants of one session, to delete the data of a player who asks for it. */
function SessionParticipants({
  session,
  onChanged,
}: {
  session: SessionAdmin;
  onChanged: () => void;
}) {
  const load = useCallback(
    (signal: AbortSignal) => api.adminParticipants(session.id, signal),
    [session.id],
  );
  const participants = useAsync(load);
  const action = useAction();
  const { notify } = useToast();

  const remove = async (id: string, name: string) => {
    const result = await action.run(() => api.deleteParticipant(id));
    if (result !== undefined) {
      notify(`The data of ${name} is deleted`);
    }
    await participants.reload();
    onChanged();
  };

  return (
    <div className="admin-participants">
      <h3>Participants of {session.name}</h3>
      <p className="hint">
        Deleting removes the name and the survey answers; the log keeps the moves without a name.
      </p>
      {participants.loading && participants.data === null ? <LoadingState /> : null}
      <ErrorBanner error={participants.error} />
      <ErrorBanner error={action.error} />
      {participants.data !== null && participants.data.length === 0 ? (
        <p>Nobody in this session.</p>
      ) : null}
      <ul className="plain-list">
        {(participants.data ?? []).map((row) => (
          <li key={row.id} className="participant">
            <span>
              {row.display_name}
              <span className="card-meta">
                {" "}
                {row.team_name ?? "no team"}, {row.survey_answers} survey answer
                {row.survey_answers === 1 ? "" : "s"}
              </span>
            </span>
            <ConfirmButton
              label="Delete participant data"
              question={`Delete the data of ${row.display_name}?`}
              busy={action.busy}
              onConfirm={() => void remove(row.id, row.display_name)}
            />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Sessions() {
  const load = useCallback((signal: AbortSignal) => api.adminSessions(signal), []);
  const sessions = useAsync(load);
  const action = useAction();
  const { notify } = useToast();
  const [openId, setOpenId] = useState<string | null>(null);
  const open = (sessions.data ?? []).find((row) => row.id === openId);

  const remove = async (row: SessionAdmin) => {
    const result = await action.run(() => api.deleteSession(row.id));
    if (result !== undefined) {
      notify(`${row.name} is deleted`);
      if (openId === row.id) {
        setOpenId(null);
      }
    }
    await sessions.reload();
  };

  return (
    <section className="panel" aria-labelledby="admin-sessions">
      <h2 id="admin-sessions">Sessions</h2>
      <p className="hint">Only a finished session can be deleted, with everything in it.</p>
      {sessions.loading && sessions.data === null ? <LoadingState /> : null}
      <ErrorBanner error={sessions.error} />
      <ErrorBanner error={action.error} />
      {sessions.data !== null && sessions.data.length === 0 ? <p>No sessions yet.</p> : null}
      {sessions.data !== null && sessions.data.length > 0 ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Session</th>
                <th scope="col">Join code</th>
                <th scope="col">Status</th>
                <th scope="col">Facilitator</th>
                <th scope="col">Participants</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {sessions.data.map((row) => (
                <tr key={row.id}>
                  <th scope="row">{row.name}</th>
                  <td>
                    <code>{row.join_code}</code>
                  </td>
                  <td>{row.status}</td>
                  <td>{row.facilitator_name}</td>
                  <td>{row.participants}</td>
                  <td className="admin-actions">
                    <button
                      type="button"
                      className="secondary"
                      aria-expanded={openId === row.id}
                      aria-label={`Participants of ${row.name}`}
                      onClick={() => setOpenId(openId === row.id ? null : row.id)}
                    >
                      Participants
                    </button>
                    {row.status === "finished" ? (
                      <ConfirmButton
                        label="Delete session"
                        question={`Delete ${row.name} with everything in it?`}
                        busy={action.busy}
                        onConfirm={() => void remove(row)}
                      />
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {open !== undefined ? (
        <SessionParticipants
          key={open.id}
          session={open}
          onChanged={() => void sessions.reload()}
        />
      ) : null}
    </section>
  );
}

/** US-28: the administrator's page. The server answers 403 to everybody else. */
export function AdminPage() {
  return (
    <section>
      <h1>Administration</h1>
      <Facilitators />
      <Sessions />
    </section>
  );
}
