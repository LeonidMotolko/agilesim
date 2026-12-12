import { useEffect, useRef, useState } from "react";

/**
 * A button for an action that cannot be undone: the first press asks on the spot, a second
 * press confirms. No browser dialog, so it works the same everywhere and in tests.
 *
 * The pressed button is replaced each time, so focus is moved on purpose (WCAG 2.4.3): to
 * "Cancel" when the question opens (the safe choice), and back to the trigger after "Cancel" or
 * "Yes" (once the action has finished and the trigger is enabled again, if it is still there).
 */
export function ConfirmButton({
  label,
  question,
  busy = false,
  onConfirm,
}: {
  label: string;
  question: string;
  busy?: boolean;
  onConfirm: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  // Set when the question closes, so the first render that shows the trigger focuses it, and
  // the first render of the trigger on mount does not.
  const returnFocus = useRef(false);

  useEffect(() => {
    if (asking) {
      cancelRef.current?.focus();
      return;
    }
    const trigger = triggerRef.current;
    if (returnFocus.current && trigger !== null && !trigger.disabled) {
      returnFocus.current = false;
      trigger.focus();
    }
  }, [asking, busy]);

  const close = () => {
    returnFocus.current = true;
    setAsking(false);
  };

  if (!asking) {
    return (
      <button
        ref={triggerRef}
        type="button"
        className="secondary"
        disabled={busy}
        onClick={() => setAsking(true)}
      >
        {label}
      </button>
    );
  }
  return (
    <span className="confirm-step" role="group" aria-label={question}>
      <span>{question}</span>
      <button
        type="button"
        className="danger"
        disabled={busy}
        onClick={() => {
          close();
          onConfirm();
        }}
      >
        Yes, {label.toLowerCase()}
      </button>
      <button ref={cancelRef} type="button" className="secondary" disabled={busy} onClick={close}>
        Cancel
      </button>
    </span>
  );
}
