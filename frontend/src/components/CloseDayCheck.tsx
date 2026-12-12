import { useEffect, useRef, useState } from "react";

import type { GameEvent } from "../types/api";

/** Events the facilitator has not applied or dismissed yet. */
export function waitingEvents(events: GameEvent[]): GameEvent[] {
  return events.filter((event) => event.status === "proposed" || event.status === "confirmed");
}

/** What the facilitator chose in the dialog. */
export interface CloseChoice {
  switchOnWipLimits: boolean;
  /** The waiting events shown in the dialog, to dismiss (m6); null when none was shown. */
  dismissEventIds: string[] | null;
}

/**
 * Asks before a day is closed when something is still open: an event that was neither applied
 * nor dismissed (US-11), or, at the end of Round 1, the WIP limits that Round 2 needs (US-15).
 * It takes the focus when it opens, because "Close day" is disabled while it is shown (the page
 * gives the focus back to "Close day" afterwards).
 */
export function CloseDayCheck({
  day,
  finishing,
  waiting,
  offerWipLimits,
  busy,
  onConfirm,
  onCancel,
}: {
  day: number;
  finishing: boolean;
  waiting: GameEvent[];
  offerWipLimits: boolean;
  busy: boolean;
  onConfirm: (choice: CloseChoice) => void;
  onCancel: () => void;
}) {
  const [switchOn, setSwitchOn] = useState(true);
  const sectionRef = useRef<HTMLElement>(null);
  const action = finishing ? "finish the game" : `close day ${day}`;

  useEffect(() => {
    sectionRef.current?.focus();
  }, []);

  return (
    <section
      ref={sectionRef}
      tabIndex={-1}
      className="close-check"
      aria-label="Before closing the day"
    >
      {waiting.length > 0 ? (
        <p>
          {waiting.length === 1 ? "This event is" : "These events are"} still waiting:{" "}
          <strong>{waiting.map((event) => event.title).join(", ")}</strong>. Apply{" "}
          {waiting.length === 1 ? "it" : "them"} in Events first, or confirm:{" "}
          {waiting.length === 1 ? "it is" : "they are"} then dismissed.
        </p>
      ) : null}
      {offerWipLimits ? (
        <label className="close-check-option">
          <input
            type="checkbox"
            checked={switchOn}
            onChange={(event) => setSwitchOn(event.target.checked)}
          />
          Switch on the WIP limits for Round 2 (Analysis 2, Development 3, Testing 2)
        </label>
      ) : null}
      <div className="close-check-actions">
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            onConfirm({
              switchOnWipLimits: offerWipLimits && switchOn,
              dismissEventIds: waiting.length > 0 ? waiting.map((event) => event.id) : null,
            })
          }
        >
          Confirm: {action}
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}
