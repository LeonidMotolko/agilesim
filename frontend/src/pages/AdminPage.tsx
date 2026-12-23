import { useCallback, useState } from "react";

import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorBanner } from "../components/ErrorBanner";
import { LoadingState } from "../components/LoadingState";
import { useToast } from "../components/Toasts";
import { useAction } from "../hooks/useAction";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { SessionAdmin, Template } from "../types/api";
import { type CardDraft, type EventDraft, templateChanges } from "../utils/templates";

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
                  <td>
                    <div className="admin-actions">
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
                    </div>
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

function TemplateEditor({
  template,
  onSaved,
  onClose,
}: {
  template: Template;
  onSaved: (saved: Template) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(template.name);
  const [cards, setCards] = useState<Record<number, CardDraft>>(() =>
    Object.fromEntries(
      template.cards.map((card) => [card.number, { title: card.title, value: String(card.value) }]),
    ),
  );
  const [events, setEvents] = useState<Record<string, EventDraft>>(() =>
    Object.fromEntries(
      template.events.map((event) => [
        event.code,
        { title: event.title, description: event.description },
      ]),
    ),
  );
  const action = useAction();
  const { notify } = useToast();
  const changes = templateChanges(template, name, cards, events);

  const save = async () => {
    if (changes === null) {
      return;
    }
    const saved = await action.run(() => api.editTemplate(template.code, changes));
    if (saved !== undefined) {
      notify(
        `Saved as version ${saved.version}. New sessions use it; existing sessions keep theirs.`,
      );
      onSaved(saved);
    }
  };

  const setCard = (number: number, change: Partial<CardDraft>) =>
    setCards((current) => {
      const draft = current[number] ?? { title: "", value: "" };
      return { ...current, [number]: { ...draft, ...change } };
    });
  const setEvent = (code: string, change: Partial<EventDraft>) =>
    setEvents((current) => {
      const draft = current[code] ?? { title: "", description: "" };
      return { ...current, [code]: { ...draft, ...change } };
    });

  return (
    <form
      className="admin-template"
      aria-labelledby="template-editor"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <h3 id="template-editor">
        {template.name}, version {template.version}
      </h3>
      <p className="hint">
        Saving keeps this version as it is and adds version {template.version + 1}. Stages, work
        squares, the start board and event effects stay the same, so the rules do not change.
      </p>
      <label>
        Template name
        <input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} required />
      </label>
      {template.cards.length > 0 ? (
        <div className="table-wrap">
          <table>
            <caption>Cards</caption>
            <thead>
              <tr>
                <th scope="col">Card</th>
                <th scope="col">Title</th>
                <th scope="col">Value ($)</th>
                <th scope="col">Work squares</th>
              </tr>
            </thead>
            <tbody>
              {template.cards.map((card) => (
                <tr key={card.number}>
                  <th scope="row">
                    ID-{card.number}
                    {card.is_emergency ? <span className="chip">emergency</span> : null}
                  </th>
                  <td>
                    <input
                      aria-label={`Title of ID-${card.number}`}
                      value={cards[card.number]?.title ?? ""}
                      maxLength={200}
                      required
                      onChange={(e) => setCard(card.number, { title: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Value of ID-${card.number}`}
                      type="number"
                      min={0}
                      max={10000}
                      step="0.01"
                      required
                      value={cards[card.number]?.value ?? ""}
                      onChange={(e) => setCard(card.number, { value: e.target.value })}
                    />
                  </td>
                  <td className="card-meta">
                    {template.stages
                      .filter((stage) => card.work[stage] !== undefined)
                      .map((stage) => `${stage} ${card.work[stage]}`)
                      .join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>This template has no cards: its backlog is written in each session.</p>
      )}
      {template.events.length > 0 ? (
        <fieldset>
          <legend>Event cards</legend>
          {template.events.map((event) => (
            <div key={event.code} className="admin-event">
              <p className="card-meta">
                Day {event.day}, effect {event.effect}
              </p>
              <label>
                Title of the day {event.day} event
                <input
                  value={events[event.code]?.title ?? ""}
                  maxLength={120}
                  required
                  onChange={(e) => setEvent(event.code, { title: e.target.value })}
                />
              </label>
              <label>
                Text of the day {event.day} event
                <textarea
                  value={events[event.code]?.description ?? ""}
                  maxLength={2000}
                  rows={2}
                  required
                  onChange={(e) => setEvent(event.code, { description: e.target.value })}
                />
              </label>
            </div>
          ))}
        </fieldset>
      ) : null}
      <ErrorBanner error={action.error} />
      <div className="admin-actions">
        <button type="submit" disabled={action.busy || changes === null}>
          Save as version {template.version + 1}
        </button>
        <button type="button" className="secondary" onClick={onClose}>
          Close
        </button>
      </div>
    </form>
  );
}

function Templates() {
  const load = useCallback((signal: AbortSignal) => api.adminTemplates(signal), []);
  const templates = useAsync(load);
  const [openCode, setOpenCode] = useState<string | null>(null);
  const loadOpen = useCallback(
    (signal: AbortSignal): Promise<Template | null> =>
      openCode === null ? Promise.resolve(null) : api.adminTemplate(openCode, signal),
    [openCode],
  );
  const open = useAsync(loadOpen);

  return (
    <section className="panel" aria-labelledby="admin-templates">
      <h2 id="admin-templates">Scenario templates</h2>
      <p className="hint">
        An edit is saved as a new version. New sessions start from the latest version; sessions that
        already exist keep the version they began with, so their results do not change.
      </p>
      {templates.loading && templates.data === null ? <LoadingState /> : null}
      <ErrorBanner error={templates.error} />
      {templates.data !== null ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Template</th>
                <th scope="col">Version</th>
                <th scope="col">Cards</th>
                <th scope="col">Events</th>
                <th scope="col">Sessions</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {templates.data.map((row) => (
                <tr key={row.code}>
                  <th scope="row">{row.name}</th>
                  <td>{row.version}</td>
                  <td>{row.cards}</td>
                  <td>{row.events}</td>
                  <td>{row.sessions}</td>
                  <td>
                    <button
                      type="button"
                      className="secondary"
                      aria-expanded={openCode === row.code}
                      aria-label={`Edit ${row.name}`}
                      onClick={() => setOpenCode(openCode === row.code ? null : row.code)}
                    >
                      Edit
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {openCode !== null && open.loading && open.data === null ? <LoadingState /> : null}
      <ErrorBanner error={open.error} />
      {openCode !== null && open.data !== null && open.data.code === openCode ? (
        <TemplateEditor
          key={`${open.data.code}-${open.data.version}`}
          template={open.data}
          onSaved={() => {
            void open.reload();
            void templates.reload();
          }}
          onClose={() => setOpenCode(null)}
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
      <Templates />
    </section>
  );
}
