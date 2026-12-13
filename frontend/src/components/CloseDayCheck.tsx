import { useEffect, useRef } from "react";

/**
 * Asks the facilitator before she forces a team's day closed (feedback of 12 December). The
 * server refused the normal close because a condition is not met (a die not rolled, no point
 * spent today) and said which; forcing skips only those checks. The question takes the focus
 * when it opens, because the team's "Close day" button is disabled while it is shown (the panel
 * gives the focus back to that button afterwards).
 */
export function CloseDayCheck({
  teamName,
  day,
  reason,
  busy,
  onConfirm,
  onCancel,
}: {
  teamName: string;
  day: number;
  /** The server's sentence: what is still missing. */
  reason: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    sectionRef.current?.focus();
  }, []);

  return (
    <section
      ref={sectionRef}
      tabIndex={-1}
      className="close-check"
      aria-label={`Before closing day ${day} of ${teamName}`}
    >
      <p>
        <strong>
          {teamName} cannot close day {day} yet:
        </strong>{" "}
        {reason}
      </p>
      <p>You can close it anyway; the team then starts its next day as it is.</p>
      <div className="close-check-actions">
        <button type="button" disabled={busy} onClick={onConfirm}>
          Close day {day} anyway
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </section>
  );
}
