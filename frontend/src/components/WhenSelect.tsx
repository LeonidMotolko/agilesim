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

/** The days that can still come for at least one of the teams: after the day of the slowest. */
export function daysToCome(currentDays: number[], totalDays: number): number[] {
  const first = (currentDays.length > 0 ? Math.min(...currentDays) : 0) + 1;
  return Array.from({ length: Math.max(0, totalDays - first + 1) }, (_, index) => first + index);
}

/** The wanted moment, or the nearest one that is still possible for the chosen teams. */
export function possibleWhen(
  wanted: WhenChoice | null,
  days: number[],
  lobby: boolean,
): WhenChoice {
  const first = days[0];
  const when = wanted ?? { timing: lobby ? "day" : "now", day: first ?? 1 };
  if (when.timing === "now") {
    return lobby ? { timing: "later", day: first ?? 1 } : when;
  }
  if (when.timing === "day" && !days.includes(when.day)) {
    return first === undefined ? { timing: "later", day: 1 } : { timing: "day", day: first };
  }
  return when;
}

/**
 * When one event hits the teams. Every event has its own choice (feedback of 24 December: one
 * choice for all of them changed every button at once). Every team plays at its own pace, so
 * "day 4" means the moment each team begins its own day 4.
 */
export function WhenSelect({
  id,
  label,
  compact = false,
  value,
  days,
  lobby,
  onChange,
}: {
  id: string;
  label: string;
  /** In a list: the label is only read out. */
  compact?: boolean;
  value: WhenChoice;
  days: number[];
  /** There is no day yet, events can only be planned. */
  lobby: boolean;
  onChange: (value: WhenChoice) => void;
}) {
  return (
    <div className={compact ? "when-select" : "field when-select"}>
      <label htmlFor={id} className={compact ? "visually-hidden" : undefined}>
        {label}
      </label>
      <select
        id={id}
        value={value.timing === "day" ? String(value.day) : value.timing}
        onChange={(event) => {
          const chosen = event.target.value;
          onChange(
            chosen === "now" || chosen === "later"
              ? { ...value, timing: chosen }
              : { timing: "day", day: Number(chosen) },
          );
        }}
      >
        {lobby ? null : <option value="now">Now</option>}
        {days.map((day) => (
          <option key={day} value={day}>
            Day {day}
          </option>
        ))}
        <option value="later">Decide later</option>
      </select>
    </div>
  );
}
