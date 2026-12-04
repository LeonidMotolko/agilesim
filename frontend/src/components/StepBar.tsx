import { useState } from "react";

import type { GameStep } from "../types/api";

/**
 * The current step of the game for the facilitator (US-32): what to do now, why the day cannot
 * be closed yet, and the rule of the step behind a help button whose openings are counted.
 */
export function StepBar({ step, onHelpOpened }: { step: GameStep; onHelpOpened: () => void }) {
  const [helpOpen, setHelpOpen] = useState(false);

  const toggleHelp = () => {
    if (!helpOpen) {
      onHelpOpened();
    }
    setHelpOpen(!helpOpen);
  };

  return (
    <section className={`step-bar step-${step.code}`} aria-label="Current step">
      <div className="step-bar-text">
        <strong className="step-title">{step.title}</strong>
        <span className="step-detail">{step.detail}</span>
      </div>
      <button
        type="button"
        className="secondary"
        aria-expanded={helpOpen}
        aria-controls="step-help"
        onClick={toggleHelp}
      >
        {helpOpen ? "Hide help" : "Help"}
      </button>
      {helpOpen ? (
        <p id="step-help" className="step-help">
          {step.help}
        </p>
      ) : null}
    </section>
  );
}
