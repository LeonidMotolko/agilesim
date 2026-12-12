import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { ConfirmButton } from "./ConfirmButton";

describe("ConfirmButton", () => {
  it("moves focus to Cancel when it asks, and back to the trigger after Cancel", () => {
    const onConfirm = vi.fn();
    render(<ConfirmButton label="Delete session" question="Delete it?" onConfirm={onConfirm} />);

    const trigger = screen.getByRole("button", { name: "Delete session" });
    expect(trigger).not.toHaveFocus();
    fireEvent.click(trigger);

    expect(screen.getByRole("group", { name: "Delete it?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Delete session" })).toHaveFocus();
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("confirms, and returns focus to the trigger once the action is no longer busy", () => {
    const onDone = vi.fn();
    function Page() {
      const [busy, setBusy] = useState(false);
      return (
        <>
          <ConfirmButton
            label="Delete session"
            question="Delete it?"
            busy={busy}
            onConfirm={() => {
              onDone();
              setBusy(true);
            }}
          />
          <button type="button" onClick={() => setBusy(false)}>
            answer arrives
          </button>
        </>
      );
    }
    render(<Page />);

    fireEvent.click(screen.getByRole("button", { name: "Delete session" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete session" }));
    expect(onDone).toHaveBeenCalledTimes(1);
    // While the action runs the trigger is disabled and cannot take focus yet.
    const trigger = screen.getByRole("button", { name: "Delete session" });
    expect(trigger).toBeDisabled();
    expect(trigger).not.toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "answer arrives" }));
    expect(trigger).toBeEnabled();
    expect(trigger).toHaveFocus();
  });
});
