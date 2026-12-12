import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

/**
 * A select whose choice is saved by a deliberate act, not by every change event.
 *
 * On Windows, and in Chrome on Linux, an arrow key on a closed select changes the value and
 * fires "change" at once. A select that saved on change sent one request per key press and,
 * in a running game, could fix a player in the wrong team for good. So:
 * - a choice made with the pointer (mouse, touch) is saved at once: picking an option from the
 *   open list is already a deliberate act;
 * - a choice made with the keyboard is only a draft: Enter, or the button that appears next to
 *   the select, saves it; Escape goes back to the saved value.
 *
 * The select stays enabled while a save runs (a second save is ignored), so it keeps the focus.
 */
export function CommitSelect({
  label,
  value,
  disabled = false,
  busy = false,
  commitText,
  commitLabel,
  onCommit,
  children,
}: {
  /** The accessible name of the select. */
  label: string;
  /** The saved value. */
  value: string;
  disabled?: boolean;
  /** True while another action of the panel runs: no save starts. */
  busy?: boolean;
  /** The visible text of the save button, e.g. "Assign". */
  commitText: string;
  /** The accessible name of the save button, e.g. "Assign Boris". */
  commitLabel: string;
  /** Saves the value; resolves to true when it was saved. */
  onCommit: (value: string) => Promise<boolean>;
  /** The options. */
  children: ReactNode;
}) {
  // The choice not yet reflected by `value`, and the last choice that was saved: after a save
  // the select keeps showing it until the reloaded value arrives, without offering to save it.
  const [draft, setDraft] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [savedValue, setSavedValue] = useState(value);
  const saving = useRef(false);
  const fromKeyboard = useRef(false);
  const selectRef = useRef<HTMLSelectElement>(null);
  const hintId = useId();

  // A new saved value (after our save, or changed by someone else) replaces any draft.
  if (value !== savedValue) {
    setSavedValue(value);
    setDraft(null);
    setSaved(null);
  }

  const commit = async (next: string) => {
    if (busy || disabled || saving.current || next === value) {
      return;
    }
    saving.current = true;
    let ok = false;
    try {
      ok = await onCommit(next);
    } finally {
      saving.current = false;
      if (ok) {
        setSaved(next);
      } else {
        setDraft(null); // refused: show the saved value again
      }
    }
  };

  const unsaved = draft !== null && draft !== value && draft !== saved;

  const handleKeyDown = (event: KeyboardEvent<HTMLSelectElement>) => {
    if (event.key === "Enter") {
      if (draft !== null && unsaved) {
        event.preventDefault();
        void commit(draft);
      }
      return;
    }
    if (event.key === "Escape") {
      if (unsaved) {
        event.preventDefault();
        setDraft(null);
      }
      return;
    }
    if (event.key !== "Tab" && event.key !== "Shift") {
      fromKeyboard.current = true;
    }
  };

  return (
    <span className="commit-select">
      <select
        ref={selectRef}
        aria-label={label}
        aria-describedby={hintId}
        value={draft ?? value}
        disabled={disabled}
        onPointerDown={() => {
          fromKeyboard.current = false;
        }}
        onMouseDown={() => {
          fromKeyboard.current = false;
        }}
        onKeyDown={handleKeyDown}
        onChange={(event) => {
          const next = event.target.value;
          setDraft(next);
          if (!fromKeyboard.current) {
            void commit(next);
          }
        }}
      >
        {children}
      </select>
      <span id={hintId} className="visually-hidden">
        With the keyboard, press Enter to save the choice.
      </span>
      {draft !== null && unsaved ? (
        <button
          type="button"
          className="secondary commit-select-save"
          aria-label={commitLabel}
          disabled={busy}
          onClick={() => {
            // The button disappears once the choice is saved: keep the focus on the select.
            selectRef.current?.focus();
            void commit(draft);
          }}
        >
          {commitText}
        </button>
      ) : null}
    </span>
  );
}
