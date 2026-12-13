import type { LiveStatus } from "../hooks/useVersion";

/**
 * A small mark in the status bar: "Live" while the server pushes the changes, "Reconnecting"
 * while the page asks for them every second instead. Nothing while the stream opens or when
 * there is none. It is not a live region: a flapping connection must not keep interrupting a
 * screen reader, and the page works the same either way.
 */
export function LiveIndicator({ status }: { status: LiveStatus }) {
  if (status === "live") {
    return (
      <p className="live-indicator live-on">
        <span className="live-dot" aria-hidden="true" />
        Live<span className="visually-hidden">: changes appear as they happen</span>
      </p>
    );
  }
  if (status === "reconnecting") {
    return (
      <p className="live-indicator live-off">
        <span className="live-dot" aria-hidden="true" />
        Reconnecting
        <span className="visually-hidden">: the page checks for changes every second</span>
      </p>
    );
  }
  return null;
}
