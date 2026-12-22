import type { Retro } from "../types/api";
import { RetroTimer } from "./RetroTimer";

/** "day 4" or "days 1–4": the days a retrospective looks back on. */
export function retroDays(retro: Retro): string {
  return retro.first_day === retro.after_day
    ? `day ${retro.after_day}`
    : `days ${retro.first_day}–${retro.after_day}`;
}

/**
 * What a team sees during its retrospective (US-22): the numbers of the days it looks back on
 * and the questions of the scenario. The board below stays in view but nobody can act.
 */
export function TeamRetro({ retro }: { retro: Retro }) {
  const numbers: [string, string][] = [
    ["Cards in Done", String(retro.done_cards)],
    ["Stuck in Development or Testing", String(retro.stuck_cards)],
    ["Money earned", `$${retro.money_earned}`],
    ["Points spent", String(retro.points_spent)],
  ];
  return (
    <section className="panel team-retro" aria-labelledby="team-retro-title">
      <div className="team-retro-head">
        <h2 id="team-retro-title">
          Retrospective {retro.number}: {retroDays(retro)}
        </h2>
        <RetroTimer secondsLeft={retro.seconds_left} />
      </div>
      <dl className="retro-numbers">
        {numbers.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <ul>
        <li>Where did cards wait, and why?</li>
        <li>Did the points you spent turn into money?</li>
        <li>What will your team change from the next day on?</li>
      </ul>
      <p className="hint">Your facilitator ends the retrospective; then your team plays on.</p>
    </section>
  );
}
