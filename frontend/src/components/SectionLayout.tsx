import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";

/** Something in a section that needs attention: a short mark and what it means in words. */
export interface SectionBadge {
  /** What the badge shows: a count or one short word. */
  text: string;
  /** What screen readers hear after the section's name, e.g. "2 events wait for you". */
  label: string;
}

export interface SectionItem<T extends string = string> {
  id: T;
  label: string;
  badge?: SectionBadge | null;
}

/** The query parameter of the open section: `?view=teams`, so reload and Back keep it. */
export const VIEW_PARAM = "view";

/** The section the address asks for, or the fallback when it names none of these. */
export function useSection<T extends string>(ids: readonly T[], fallback: T): T {
  const [params] = useSearchParams();
  const wanted = params.get(VIEW_PARAM);
  return ids.find((id) => id === wanted) ?? fallback;
}

/**
 * The page of a session in sections (feedback of 13 December): a status bar on top that every
 * section keeps (game status, timer, pause, live messages), a sidebar of sections and the open
 * section. Under about 900 px the sidebar folds into a "Sections" menu.
 *
 * The sidebar holds links, so the open section is part of the address (`?view=`); the active
 * link has aria-current="page". When another section opens, its first heading takes the focus
 * (WCAG 2.4.3), so a keyboard or screen reader user lands at the start of the new content.
 */
export function SectionLayout<T extends string>({
  items,
  active,
  top,
  variant = "sidebar",
  children,
}: {
  items: SectionItem<T>[];
  active: T;
  /** The status bar above the sections. */
  top: ReactNode;
  /**
   * "sidebar": the sections stand on the left (the facilitator has eleven). "tabs": a row above
   * the section, so a player's board gets the whole width; the row scrolls on a phone.
   */
  variant?: "sidebar" | "tabs";
  /** The open section. */
  children: ReactNode;
}) {
  const mainRef = useRef<HTMLDivElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const shown = useRef(active);
  const [open, setOpen] = useState(false);
  const listId = useId();
  const listRef = useRef<HTMLUListElement>(null);
  const activeLabel = items.find((item) => item.id === active)?.label ?? "";

  // A phone shows the tabs as one row that scrolls: the open one is never left past its edge.
  useEffect(() => {
    const list = listRef.current;
    const tab = list?.querySelector<HTMLElement>('[aria-current="page"]')?.parentElement;
    if (list !== null && tab !== null && tab !== undefined) {
      list.scrollLeft = tab.offsetLeft - (list.clientWidth - tab.offsetWidth) / 2;
    }
  }, [active]);

  useEffect(() => {
    // The first render (and a reload) keeps the focus where the browser put it.
    if (shown.current === active) {
      return;
    }
    shown.current = active;
    const main = mainRef.current;
    if (main === null) {
      return;
    }
    const target = main.querySelector<HTMLElement>("h1, h2") ?? main;
    if (!target.hasAttribute("tabindex")) {
      target.setAttribute("tabindex", "-1");
    }
    target.focus();
  }, [active]);

  const closeOnEscape = (event: KeyboardEvent) => {
    if (event.key === "Escape" && open) {
      setOpen(false);
      toggleRef.current?.focus();
    }
  };

  return (
    <div className="sections">
      <div className="sections-top">{top}</div>
      <div className={`sections-body sections-${variant}`}>
        <nav
          className="sections-nav"
          aria-label="Session sections"
          data-open={open}
          onKeyDown={closeOnEscape}
        >
          {/* Shown only on narrow screens (styles.css); wide screens always show the list. */}
          <button
            type="button"
            ref={toggleRef}
            className="sections-toggle"
            aria-expanded={open}
            aria-controls={listId}
            onClick={() => setOpen(!open)}
          >
            Sections: {activeLabel}
          </button>
          <ul id={listId} ref={listRef} className="sections-list">
            {items.map((item) => (
              <li key={item.id}>
                <Link
                  to={{ search: `?${VIEW_PARAM}=${item.id}` }}
                  className="sections-link"
                  aria-current={item.id === active ? "page" : undefined}
                  // The name carries the badge as words ("Team, your team's day can be closed");
                  // an aria-label keeps it the same in every browser, where nested spans may add
                  // a space before the comma.
                  aria-label={
                    item.badge !== undefined && item.badge !== null
                      ? `${item.label}, ${item.badge.label}`
                      : undefined
                  }
                  onClick={() => setOpen(false)}
                >
                  <span className="sections-label">{item.label}</span>
                  {item.badge !== undefined && item.badge !== null ? (
                    <span
                      className={`nav-badge${/^\d+$/.test(item.badge.text) ? "" : " nav-badge-word"}`}
                      aria-hidden="true"
                    >
                      {item.badge.text}
                    </span>
                  ) : null}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <div className="sections-main" ref={mainRef}>
          {children}
        </div>
      </div>
    </div>
  );
}

/** A section that has nothing to show yet: a heading (it takes the focus) and what comes. */
export function SectionPlaceholder({ title, children }: { title: string; children: ReactNode }) {
  const headingId = useId();
  return (
    <section className="panel section-placeholder" aria-labelledby={headingId}>
      <h2 id={headingId}>{title}</h2>
      <p className="muted">{children}</p>
    </section>
  );
}
