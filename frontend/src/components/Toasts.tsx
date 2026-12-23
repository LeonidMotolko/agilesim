import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

type ToastKind = "info" | "error";

interface Toast {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastApi {
  notify: (message: string, kind?: ToastKind) => void;
}

// Two at most: more of them cover the board on a laptop and the stage tabs on a phone.
const MAX_TOASTS = 2;
const INFO_MS = 4000;

// Without a provider (in small component tests) notifying does nothing.
const ToastContext = createContext<ToastApi>({ notify: () => undefined });

/** The text for a live region: a repeated message gets a trailing space so it is read again. */
function nextAnnouncement(current: string, message: string): string {
  return current === message ? `${message}\u00a0` : message;
}

/**
 * Short messages that float over the page. They never take part in the layout, so showing
 * one cannot push the board around.
 *
 * Screen readers hear them through two live regions that exist from the first render (a region
 * inserted together with its text is often not read): info politely, errors assertively. The
 * regions carry aria-live but no role, so they never add a second "alert" or "status" next to
 * the page's own banners. Info toasts close after a few seconds; error toasts stay until they
 * are dismissed or replaced, so nobody has to read a refusal against the clock (WCAG 2.2.1).
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [polite, setPolite] = useState("");
  const [assertive, setAssertive] = useState("");
  const nextId = useRef(1);
  const timers = useRef<number[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const notify = useCallback(
    (message: string, kind: ToastKind = "info") => {
      const id = nextId.current;
      nextId.current += 1;
      // The same message again replaces the one on screen instead of stacking up beside it.
      setToasts((current) => [
        ...current.filter((toast) => toast.message !== message).slice(-(MAX_TOASTS - 1)),
        { id, kind, message },
      ]);
      if (kind === "error") {
        setAssertive((current) => nextAnnouncement(current, message));
      } else {
        setPolite((current) => nextAnnouncement(current, message));
        timers.current.push(window.setTimeout(() => dismiss(id), INFO_MS));
      }
    },
    [dismiss],
  );

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach((timer) => window.clearTimeout(timer));
  }, []);

  const api = useMemo(() => ({ notify }), [notify]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="visually-hidden" aria-live="polite" aria-atomic="true">
        {polite}
      </div>
      <div className="visually-hidden" aria-live="assertive" aria-atomic="true">
        {assertive}
      </div>
      <div className="toasts">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast-${toast.kind}`}>
            <span>{toast.message}</span>
            <button
              type="button"
              className="toast-close"
              aria-label="Dismiss"
              onClick={() => dismiss(toast.id)}
            >
              ×
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  return useContext(ToastContext);
}
