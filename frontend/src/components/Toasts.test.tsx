import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider, useToast } from "./Toasts";

function Buttons() {
  const { notify } = useToast();
  return (
    <>
      <button type="button" onClick={() => notify("Die rolled")}>
        info
      </button>
      <button type="button" onClick={() => notify("Not allowed", "error")}>
        error
      </button>
    </>
  );
}

function renderToasts() {
  const view = render(
    <ToastProvider>
      <Buttons />
    </ToastProvider>,
  );
  const container = view.container;
  const toasts = container.querySelector<HTMLElement>(".toasts");
  if (toasts === null) {
    throw new Error("the toast container is missing");
  }
  return {
    /** The floating toasts a sighted person sees. */
    visible: () => within(toasts),
    polite: () => container.querySelector<HTMLElement>('[aria-live="polite"]'),
    assertive: () => container.querySelector<HTMLElement>('[aria-live="assertive"]'),
  };
}

describe("toasts", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("has both live regions in the page before the first message", () => {
    const { polite, assertive } = renderToasts();

    expect(polite()).toBeInTheDocument();
    expect(polite()).toBeEmptyDOMElement();
    expect(assertive()).toBeInTheDocument();
    expect(assertive()).toBeEmptyDOMElement();
  });

  it("shows a message, reads it out politely and removes it after a few seconds", () => {
    const { visible, polite, assertive } = renderToasts();

    fireEvent.click(screen.getByRole("button", { name: "info" }));
    expect(visible().getByText("Die rolled")).toBeInTheDocument();
    expect(polite()).toHaveTextContent("Die rolled");
    expect(assertive()).toBeEmptyDOMElement();

    act(() => {
      vi.advanceTimersByTime(4100);
    });
    expect(visible().queryByText("Die rolled")).not.toBeInTheDocument();
  });

  it("reads an error out assertively and keeps it until the person dismisses it", () => {
    const { visible, polite, assertive } = renderToasts();

    fireEvent.click(screen.getByRole("button", { name: "error" }));
    expect(assertive()).toHaveTextContent("Not allowed");
    expect(polite()).toBeEmptyDOMElement();

    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(visible().getByText("Not allowed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(visible().queryByText("Not allowed")).not.toBeInTheDocument();
  });

  it("does not add a second alert or status role next to the page's own banners", () => {
    renderToasts();

    fireEvent.click(screen.getByRole("button", { name: "info" }));
    fireEvent.click(screen.getByRole("button", { name: "error" }));

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows a repeated message once instead of stacking copies, and reads it again", () => {
    const { visible, assertive } = renderToasts();

    fireEvent.click(screen.getByRole("button", { name: "error" }));
    const first = assertive()?.textContent;
    fireEvent.click(screen.getByRole("button", { name: "error" }));
    // The live region's text changes on a repeat, so a screen reader announces it again.
    expect(assertive()?.textContent).not.toBe(first);
    expect(assertive()).toHaveTextContent("Not allowed");
    fireEvent.click(screen.getByRole("button", { name: "error" }));

    expect(visible().getAllByText("Not allowed")).toHaveLength(1);
  });
});
