import type { EventPlanFields } from "../types/api";

/** When an event happens: at once, when a team day begins, or on a day decided later. */
export type EventTiming = "now" | "day" | "later";

export interface WhenChoice {
  timing: EventTiming;
  /** The team day of "day". */
  day: number;
}

/** The request fields for a choice; none for an event that applies at once. */
export function planFieldsOf(when: WhenChoice): EventPlanFields {
  switch (when.timing) {
    case "now":
      return {};
    case "day":
      return { planned: true, planned_day: when.day };
    default:
      return { planned: true, planned_day: null };
  }
}

/** The word on the button that adds the event: it says the day the choice above stands on. */
export function planVerb(when: WhenChoice): string {
  return when.timing === "day" ? `Plan for day ${when.day}` : "Plan for later";
}

/** The days that can still come for at least one of the teams: after the day of the slowest. */
export function daysToCome(currentDays: number[], totalDays: number): number[] {
  const first = (currentDays.length > 0 ? Math.min(...currentDays) : 0) + 1;
  return Array.from({ length: Math.max(0, totalDays - first + 1) }, (_, index) => first + index);
}

/**
 * When the event hits the teams. Every team plays at its own pace, so "day 4" means the moment
 * each team begins its own day 4.
 */
export function WhenPicker({
  value,
  days,
  nowAllowed,
  onChange,
}: {
  value: WhenChoice;
  days: number[];
  /** False in the lobby: there is no day yet, events can only be planned. */
  nowAllowed: boolean;
  onChange: (value: WhenChoice) => void;
}) {
  const options: { timing: EventTiming; label: string; disabled: boolean }[] = [
    { timing: "now", label: "Now", disabled: !nowAllowed },
    { timing: "day", label: "On a day", disabled: days.length === 0 },
    { timing: "later", label: "Decide later", disabled: false },
  ];
  return (
    <fieldset className="when-picker">
      <legend>When it happens</legend>
      <div className="when-options">
        {options.map((option) => (
          <label key={option.timing} className="choice">
            <input
              type="radio"
              name="event-when"
              checked={value.timing === option.timing}
              disabled={option.disabled}
              onChange={() => onChange({ ...value, timing: option.timing })}
            />
            {option.label}
          </label>
        ))}
        {value.timing === "day" ? (
          <select
            aria-label="Day of the event"
            value={value.day}
            onChange={(event) => onChange({ timing: "day", day: Number(event.target.value) })}
          >
            {days.map((day) => (
              <option key={day} value={day}>
                Day {day}
              </option>
            ))}
          </select>
        ) : null}
      </div>
      <p className="hint">
        {value.timing === "now"
          ? "The event hits the chosen teams at once, on the day each team is on."
          : value.timing === "day"
            ? `The event hits each chosen team by itself when that team begins day ${value.day}.`
            : "The event waits under “Planned events” until you give it a day or apply it."}
      </p>
    </fieldset>
  );
}
