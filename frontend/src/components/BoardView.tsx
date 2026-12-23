import {
  type DragEvent,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { STAGES, WORK_STAGES, nextStage, stageLabel, stateLabel } from "../constants";
import { prefersReducedMotion } from "../utils/motion";
import type { Board, Card, WipCounter } from "../types/api";

/** Moves a card; may resolve to false when the move failed (then focus stays where it is). */
type MoveHandler = (card: Card, target: string) => void | Promise<boolean>;

interface BoardViewProps {
  board: Board;
  /** Cards get action buttons when these are given (players only). */
  onMove?: MoveHandler;
  onSelect?: (card: Card) => void;
  selectedCardId?: string | null;
  busy?: boolean;
}

/** The two columns of a work stage; the API's state "ready" is labelled "Done". */
const SUB_COLUMNS: { state: "in_progress" | "ready"; label: string }[] = [
  { state: "in_progress", label: stateLabel("in_progress") },
  { state: "ready", label: stateLabel("ready") },
];
const LANDING_MS = 520;
/** The data type a dragged card carries; other drags (text, files) are not accepted. */
const DRAG_TYPE = "application/x-agilesim-card";

function isWorkStage(code: string): boolean {
  return WORK_STAGES.some((stage) => stage === code);
}

/**
 * Plays a short landing animation on a card that has just arrived in another column. The first
 * render, and cards that did not change column, stay still.
 */
function useLandingAnimation(board: Board) {
  const boardRef = useRef<HTMLDivElement>(null);
  const previous = useRef<Map<string, string> | null>(null);

  useLayoutEffect(() => {
    const before = previous.current;
    const now = new Map<string, string>(board.cards.map((card) => [card.id, card.stage]));
    previous.current = now;
    const root = boardRef.current;
    if (before === null || root === null || prefersReducedMotion()) {
      return;
    }
    root.querySelectorAll<HTMLElement>("[data-card-id]").forEach((element) => {
      const id = element.dataset.cardId;
      const was = id === undefined ? undefined : before.get(id);
      if (id === undefined || was === undefined || was === now.get(id)) {
        return;
      }
      if (typeof element.animate === "function") {
        element.animate(
          [
            { transform: "translateX(-34px) scale(0.94)", opacity: 0.15 },
            { transform: "translateX(4px) scale(1.02)", opacity: 1, offset: 0.7 },
            { transform: "none", opacity: 1 },
          ],
          { duration: LANDING_MS, easing: "cubic-bezier(0.2, 0.9, 0.3, 1)" },
        );
      }
    });
  }, [board.cards]);

  return boardRef;
}

/**
 * A moved card is a new element in the next column, so the pressed "Move to …" button is gone
 * and focus would fall back to the page. Once the board shows the card in its target column,
 * the card takes the focus (WCAG 2.4.3; the card <li> has tabIndex -1 for this); a failed move
 * clears the request.
 */
function useFocusAfterMove(board: Board, boardRef: RefObject<HTMLDivElement | null>) {
  const pending = useRef<{ id: string; stage: string } | null>(null);

  useEffect(() => {
    const wanted = pending.current;
    if (wanted === null) {
      return;
    }
    const card = board.cards.find((item) => item.id === wanted.id);
    if (card === undefined || card.stage !== wanted.stage) {
      return;
    }
    pending.current = null;
    boardRef.current?.querySelectorAll<HTMLElement>("[data-card-id]").forEach((element) => {
      if (element.dataset.cardId === wanted.id) {
        element.focus();
      }
    });
  }, [board.cards, boardRef]);

  return (onMove: MoveHandler, card: Card, target: string) => {
    const request = { id: card.id, stage: target };
    pending.current = request;
    const result = onMove(card, target);
    if (result instanceof Promise) {
      void result.then((moved) => {
        if (!moved && pending.current === request) {
          pending.current = null;
        }
      });
    }
  };
}

function squaresOf(card: Card, stage: string) {
  const left = card.squares_left[stage];
  return left === undefined ? null : left;
}

/** The work that still comes after the card's stage (all of it for a backlog card). */
function LaterWork({ card }: { card: Card }) {
  const from = STAGES.findIndex((stage) => stage.code === card.stage);
  const later = STAGES.slice(from + 1)
    .map((stage) => ({ code: stage.code, left: squaresOf(card, stage.code) ?? 0 }))
    .filter((stage) => stage.left > 0);
  if (later.length === 0) {
    return null;
  }
  return (
    <ul className="later-work" aria-label="Work in the next stages">
      {later.map((stage) => (
        <li key={stage.code} className={`stage-${stage.code}`}>
          {stageLabel(stage.code)} <b>{stage.left}</b>
        </li>
      ))}
    </ul>
  );
}

/**
 * How much work the card still has in its current stage, as a number and as squares (feedback of
 * 13 December: "Development 3 left of 5"): full squares are left, empty ones are crossed out.
 * The text alone carries the meaning; the squares are for a quick look.
 */
export function StageProgress({ card }: { card: Card }) {
  const stage = card.stage;
  const label = stageLabel(stage);
  const left = squaresOf(card, stage) ?? 0;
  // squares_total came with migration 0018's API round; an older answer shows "3 left".
  const total = card.squares_total?.[stage];
  if (total === 0 && left === 0) {
    return <p className="card-progress card-progress-none">No {label} work</p>;
  }
  return (
    <div className={`card-progress${left === 0 ? " card-progress-finished" : ""}`}>
      <p className="card-progress-text">
        {left === 0 ? (
          `${label} done`
        ) : (
          <>
            {label}{" "}
            <span className="nowrap">
              <strong>{left}</strong> left{total !== undefined ? ` of ${total}` : ""}
            </span>
          </>
        )}
      </p>
      {left > 0 ? (
        <span className="work-squares" aria-hidden="true">
          {Array.from({ length: Math.max(total ?? 0, left) }, (_, index) => (
            <i key={index} className={index < left ? "on" : undefined} />
          ))}
        </span>
      ) : null}
    </div>
  );
}

/** Points can still go to the card: work is left in its stage, or a block has to go. */
export function canTakePoints(card: Card): boolean {
  return isWorkStage(card.stage) && (card.is_blocked || (squaresOf(card, card.stage) ?? 0) > 0);
}

/**
 * The team can pull the card into the next column today: a backlog card, or a card in the Done
 * list of its stage. A card finished today waits for the night.
 */
export function canMoveOn(card: Card): boolean {
  if (card.is_blocked) {
    return false;
  }
  if (card.stage === "backlog") {
    return true;
  }
  return isWorkStage(card.stage) && card.state === "ready" && !card.entered_today;
}

/**
 * When a card whose stage has no work left moves on (one stage a day), or null when it can move
 * today or still has work. After the last day a card finished in Testing is released to Done.
 */
export function waitText(card: Card, day: number, totalDays: number): string | null {
  if (!isWorkStage(card.stage) || canTakePoints(card) || canMoveOn(card)) {
    return null;
  }
  if (day >= totalDays) {
    return card.stage === "testing" ? "Goes to Done when the day closes" : "Finished today";
  }
  return card.entered_today && card.finished_today !== true
    ? `No work here: moves on from day ${day + 1}`
    : `Finished today: moves on from day ${day + 1}`;
}

function CardTile({
  card,
  day,
  totalDays,
  onMove,
  onSelect,
  selected,
  busy,
  dragging,
  onDragStart,
  onDragEnd,
}: {
  card: Card;
  day: number;
  totalDays: number;
  onMove?: MoveHandler;
  onSelect?: (card: Card) => void;
  selected: boolean;
  busy: boolean;
  dragging: boolean;
  onDragStart: (card: Card, event: DragEvent<HTMLLIElement>) => void;
  onDragEnd: () => void;
}) {
  const target = nextStage(card.stage);
  const label = target === null ? null : stageLabel(target);
  // One stage a day: a card finished today waits in progress until the day closes.
  const waiting = waitText(card, day, totalDays);
  const movable = target !== null && canMoveOn(card);
  // A card can be dragged only by a player, only forward, and not while a move is being sent.
  const draggable = onMove !== undefined && movable && !busy;
  const classes = ["card", `stage-${card.stage}`];
  if (selected) {
    classes.push("card-selected");
  }
  if (draggable) {
    classes.push("card-draggable");
  }
  if (dragging) {
    classes.push("card-dragging");
  }
  if (card.is_emergency) {
    classes.push("card-urgent");
  }
  if (card.is_blocked) {
    classes.push("card-blocked");
  }
  return (
    <li
      className={classes.join(" ")}
      data-card-id={card.id}
      tabIndex={onMove !== undefined ? -1 : undefined}
      draggable={draggable}
      onDragStart={draggable ? (event) => onDragStart(card, event) : undefined}
      onDragEnd={draggable ? onDragEnd : undefined}
      title={draggable && label !== null ? `Drag to ${label}, or use the button` : undefined}
    >
      {selected ? (
        // The card the spend panel works on (feedback of 13 December: make it unmistakable).
        <span className="card-selected-tag">Selected</span>
      ) : null}
      <div className="card-head">
        <strong>ID-{card.number}</strong>
        <span className="card-value">${card.value}</span>
      </div>
      <p className="card-title" title={card.title}>
        {card.title}
      </p>
      {isWorkStage(card.stage) ? <StageProgress card={card} /> : null}
      <LaterWork card={card} />
      {card.is_blocked || card.is_emergency ? (
        <p className="card-badges">
          {card.is_blocked ? <span className="badge badge-danger">Blocked</span> : null}
          {card.is_emergency ? <span className="badge badge-danger">Emergency</span> : null}
        </p>
      ) : null}
      {waiting !== null ? <p className="card-wait">{waiting}</p> : null}
      {onMove !== undefined && (movable || (onSelect !== undefined && canTakePoints(card))) ? (
        <div className="card-actions">
          {onSelect !== undefined && canTakePoints(card) ? (
            <button type="button" className="secondary" onClick={() => onSelect(card)}>
              Work on it
            </button>
          ) : null}
          {movable && target !== null && label !== null ? (
            <button
              type="button"
              className={`move stage-${target}`}
              disabled={busy}
              onClick={() => onMove(card, target)}
            >
              Move to {label}
            </button>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

function CountBadge({
  counter,
  fallback,
  enforced,
}: {
  counter: WipCounter | undefined;
  fallback: number;
  enforced: boolean;
}) {
  if (counter === undefined || counter.limit === null) {
    return <span className="column-count">{fallback}</span>;
  }
  const over = enforced && counter.count > counter.limit;
  return (
    <span
      className={`wip${over ? " wip-over" : ""}`}
      title={enforced ? "Work in progress limit" : "Limit starts in Round 2"}
    >
      <span>
        {counter.count}/{counter.limit}
      </span>
      <span className="wip-seg" aria-hidden="true">
        {Array.from({ length: counter.limit }, (_, index) => (
          <i key={index} className={index < counter.count ? "on" : undefined} />
        ))}
      </span>
    </span>
  );
}

/**
 * The columns of the board as tabs, for screens that show one or two columns at a time (hidden by
 * styles.css where the whole board fits): a tab scrolls its column into view, and the tab of the
 * column in view is marked.
 */
function StageTabs({
  board,
  boardRef,
}: {
  board: Board;
  boardRef: RefObject<HTMLDivElement | null>;
}) {
  const [active, setActive] = useState<string>(STAGES[0]?.code ?? "");

  useEffect(() => {
    const root = boardRef.current;
    if (root === null) {
      return undefined;
    }
    const follow = () => {
      const left = root.getBoundingClientRect().left;
      const columns = Array.from(root.querySelectorAll<HTMLElement>("[data-stage]"));
      const atEnd = root.scrollLeft + root.clientWidth >= root.scrollWidth - 2;
      const first = columns.find((column) => column.getBoundingClientRect().right > left + 40);
      const shown = atEnd && root.scrollLeft > 0 ? columns.at(-1) : first;
      if (shown?.dataset.stage !== undefined) {
        setActive(shown.dataset.stage);
      }
    };
    // The keyboard reaches a button of the next column: that column comes into view, whole.
    const reveal = (event: FocusEvent) => {
      const target = event.target as HTMLElement;
      const column = target.closest<HTMLElement>("[data-stage]");
      if (
        column !== null &&
        root.scrollWidth > root.clientWidth + 2 &&
        target.matches(":focus-visible")
      ) {
        root.scrollTo({ left: column.offsetLeft - root.offsetLeft });
      }
    };
    root.addEventListener("scroll", follow, { passive: true });
    root.addEventListener("focusin", reveal);
    return () => {
      root.removeEventListener("scroll", follow);
      root.removeEventListener("focusin", reveal);
    };
  }, [boardRef]);

  // The row of tabs is wider than a phone too: the tab of the shown column stays in sight.
  const tabsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const row = tabsRef.current;
    const tab = row?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (row !== null && tab !== null && tab !== undefined) {
      row.scrollLeft = tab.offsetLeft - row.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2;
    }
  }, [active]);

  const show = (code: string) => {
    const root = boardRef.current;
    const column = root?.querySelector<HTMLElement>(`[data-stage="${code}"]`);
    if (root === null || column === null || column === undefined) {
      return;
    }
    setActive(code);
    // At once: a live update during a smooth scroll makes the browser snap back to the column
    // it came from.
    root.scrollTo({ left: column.offsetLeft - root.offsetLeft });
  };

  return (
    <div className="stage-tabs" ref={tabsRef} role="group" aria-label="Show a column">
      {STAGES.map((stage) => (
        <button
          key={stage.code}
          type="button"
          className={`stage-tab stage-${stage.code}`}
          aria-pressed={active === stage.code}
          onClick={() => show(stage.code)}
        >
          {stage.label}
          <b>{board.cards.filter((card) => card.stage === stage.code).length}</b>
        </button>
      ))}
    </div>
  );
}

export function BoardView({
  board,
  onMove,
  onSelect,
  selectedCardId,
  busy = false,
}: BoardViewProps) {
  const boardRef = useLandingAnimation(board);
  const moveWithFocus = useFocusAfterMove(board, boardRef);
  const move: MoveHandler | undefined =
    onMove === undefined ? undefined : (card, target) => moveWithFocus(onMove, card, target);
  // The card being dragged and the column under the pointer. A card moves one column forward,
  // so only that column accepts the drop; the server still checks the rules (WIP, work left).
  const [dragState, setDragged] = useState<Card | null>(null);
  const [over, setOver] = useState<string | null>(null);
  // S2: a poll can move or remove the dragged card mid-drag; its <li> is then remounted and
  // dragend never fires. The drag counts only while the card is still where it started.
  const dragged =
    dragState !== null &&
    board.cards.some((card) => card.id === dragState.id && card.stage === dragState.stage)
      ? dragState
      : null;
  const dropTarget = dragged === null ? null : nextStage(dragged.stage);

  function startDrag(card: Card, event: DragEvent<HTMLLIElement>) {
    // Some browsers start a drag only when data is set.
    event.dataTransfer.setData(DRAG_TYPE, card.id);
    event.dataTransfer.setData("text/plain", `ID-${card.number}`);
    event.dataTransfer.effectAllowed = "move";
    setDragged(card);
  }

  function endDrag() {
    setDragged(null);
    setOver(null);
  }

  // A long column scrolls; tabIndex lets the keyboard reach and scroll it also on a read-only
  // board, where the cards hold no buttons (NFR-07).
  function renderCards(label: string, cards: Card[], dropHere: boolean) {
    return (
      <ul className="column-body" tabIndex={0} aria-label={label}>
        {dropHere ? (
          <li className="column-drop-hint" aria-hidden="true">
            Drop ID-{dragged?.number} here
          </li>
        ) : null}
        {cards.length === 0 && !dropHere ? (
          <li className="column-empty">Nothing here yet</li>
        ) : null}
        {cards.map((card) => (
          <CardTile
            key={card.id}
            card={card}
            day={board.day}
            totalDays={board.total_days}
            onMove={move}
            onSelect={onSelect}
            selected={selectedCardId === card.id}
            busy={busy}
            dragging={dragged?.id === card.id}
            onDragStart={startDrag}
            onDragEnd={endDrag}
          />
        ))}
      </ul>
    );
  }

  function accepts(stage: string, event: DragEvent<HTMLElement>): boolean {
    return (
      dragged !== null &&
      stage === dropTarget &&
      Array.from(event.dataTransfer.types).includes(DRAG_TYPE)
    );
  }

  return (
    // The frame is the container the layout of the board depends on (styles.css): columns side by
    // side where they fit, one column at a time with the stage tabs where they do not.
    <div className="board-frame">
      <StageTabs board={board} boardRef={boardRef} />
      {/* The board scrolls sideways on narrow screens; tabIndex lets a keyboard user focus it and
      scroll with the arrow keys even when no column holds a card yet (WCAG 2.1.1, NFR-07). */}
      <div className="board" role="region" aria-label="Board" tabIndex={0} ref={boardRef}>
        {STAGES.map((stage) => {
          const cards = board.cards.filter((card) => card.stage === stage.code);
          const counter = board.wip.find((item) => item.stage === stage.code);
          const columnClasses = ["column", `stage-${stage.code}`];
          if (dropTarget === stage.code) {
            columnClasses.push("column-drop");
          }
          if (dropTarget === stage.code && over === stage.code) {
            columnClasses.push("column-drop-over");
          }
          return (
            <section
              key={stage.code}
              data-stage={stage.code}
              className={columnClasses.join(" ")}
              aria-label={stage.label}
              onDragOver={(event) => {
                if (accepts(stage.code, event)) {
                  event.preventDefault(); // allows the drop
                  event.dataTransfer.dropEffect = "move";
                  setOver(stage.code);
                }
              }}
              onDragLeave={(event) => {
                const next = event.relatedTarget;
                if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
                  setOver((current) => (current === stage.code ? null : current));
                }
              }}
              onDrop={(event) => {
                if (dragged !== null && move !== undefined && accepts(stage.code, event)) {
                  event.preventDefault();
                  move(dragged, stage.code);
                }
                endDrag();
              }}
            >
              <div className="column-head">
                <h3>{stage.label}</h3>
                <CountBadge
                  counter={counter}
                  fallback={cards.length}
                  enforced={board.wip_limits_enabled}
                />
              </div>
              {isWorkStage(stage.code) ? (
                // A work stage has two columns, as in the supervisor's logging table: the cards
                // still worked on, and the cards whose work of the stage is done (state "ready").
                <div className="column-split">
                  {SUB_COLUMNS.map((sub) => (
                    <div key={sub.state} className="subcolumn">
                      <h4 className="subcolumn-head">{sub.label}</h4>
                      {renderCards(
                        `${stage.label} ${sub.label.toLowerCase()} cards`,
                        cards.filter(
                          (card) => (card.state === "ready") === (sub.state === "ready"),
                        ),
                        dropTarget === stage.code && sub.state === "in_progress",
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                renderCards(`${stage.label} cards`, cards, dropTarget === stage.code)
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}
