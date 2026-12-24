import { useEffect, useRef, useState } from "react";

import { stageLabel } from "../constants";
import type { Dice, WorkStage } from "../types/api";

/** Which of the nine grid cells hold a pip for each face. */
const PIPS: Record<number, number[]> = {
  1: [4],
  2: [0, 8],
  3: [0, 4, 8],
  4: [0, 2, 6, 8],
  5: [0, 2, 4, 6, 8],
  6: [0, 2, 3, 5, 6, 8],
};

const CELLS = [0, 1, 2, 3, 4, 5, 6, 7, 8];
const ROLL_SETTLE_MS = 1500;

export function DieFace({ value }: { value: number }) {
  const filled = PIPS[value];
  if (filled === undefined) {
    return <b aria-hidden="true">{value}</b>;
  }
  return (
    <span className="die-face" aria-hidden="true">
      {CELLS.map((cell) => (
        <span key={cell} className={filled.includes(cell) ? "pip pip-on" : "pip"} />
      ))}
    </span>
  );
}

/** One square per point of the roll; the squares still unspent are filled. */
export function PointMeter({ total, left }: { total: number; left: number }) {
  const squares = Array.from({ length: Math.min(total, 12) }, (_, index) => index);
  return (
    <span className="meter" role="img" aria-label={`${left} of ${total} points left`}>
      {squares.map((index) => (
        <i key={index} className={index < left ? "on" : undefined} />
      ))}
    </span>
  );
}

interface DieTrayProps {
  stage: WorkStage;
  die: Dice | undefined;
  disabled: boolean;
  /** Why this die cannot be rolled today (an applied event skips the stage), or undefined. */
  noRoll?: string;
  /** Resolves to true when the roll went through. */
  onRoll: (stage: WorkStage) => Promise<boolean>;
}

/**
 * The die of one stage: a dashed die to press until it is rolled, then the rolled face.
 *
 * The pressed button turns into the face, so after a roll from this tray the face takes the
 * focus (WCAG 2.4.3): the player hears the result and stays where she was.
 */
export function DieTray({ stage, die, disabled, noRoll, onRoll }: DieTrayProps) {
  const [rolling, setRolling] = useState(false);
  const settleTimer = useRef<number | undefined>(undefined);
  const faceRef = useRef<HTMLSpanElement>(null);
  const focusFace = useRef(false);
  const label = stageLabel(stage);
  const hintId = `die-hint-${stage}`;

  useEffect(() => () => window.clearTimeout(settleTimer.current), []);

  // The rolled die arrives with the board reload, before or after the roll's promise settles.
  useEffect(() => {
    if (die !== undefined && focusFace.current) {
      focusFace.current = false;
      // The answer can come after the player has gone down to the board: the focus must not pull
      // the page back up.
      faceRef.current?.focus({ preventScroll: true });
    }
  }, [die]);

  const roll = () => {
    setRolling(true);
    focusFace.current = true;
    void onRoll(stage).then((rolled) => {
      if (rolled) {
        settleTimer.current = window.setTimeout(() => setRolling(false), ROLL_SETTLE_MS);
      } else {
        focusFace.current = false;
        setRolling(false);
      }
    });
  };

  return (
    <li className={`die-tray stage-${stage}`}>
      {die !== undefined ? (
        <span
          key={die.value}
          ref={faceRef}
          tabIndex={-1}
          className={`die${rolling ? " die-land" : ""}`}
          role="img"
          aria-label={`${label} die shows ${die.value}`}
        >
          <DieFace value={die.value} />
        </span>
      ) : (
        <button
          type="button"
          className={`die die-empty${rolling ? " die-rolling" : ""}`}
          disabled={disabled || rolling || noRoll !== undefined}
          onClick={roll}
          aria-label={`Roll the ${label} die`}
          aria-describedby={noRoll !== undefined ? hintId : undefined}
        >
          ?
        </button>
      )}
      <span className="die-name">{label}</span>
      {die !== undefined ? (
        <PointMeter total={die.points} left={die.points_left} />
      ) : (
        <span
          className={noRoll !== undefined ? "die-hint die-no-roll" : "die-hint"}
          id={noRoll !== undefined ? hintId : undefined}
        >
          {noRoll ?? (rolling ? "Rolling" : "Press to roll")}
        </span>
      )}
    </li>
  );
}
