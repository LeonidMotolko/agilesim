import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CloseDayCheck } from "./CloseDayCheck";

function renderCheck(overrides: { onConfirm?: () => void; onCancel?: () => void } = {}) {
  return render(
    <CloseDayCheck
      teamName="Rockets"
      day={3}
      reason="Roll the Testing die first"
      busy={false}
      onConfirm={overrides.onConfirm ?? vi.fn()}
      onCancel={overrides.onCancel ?? vi.fn()}
    />,
  );
}

describe("CloseDayCheck", () => {
  it("takes the focus when it opens, since the team's Close day is disabled meanwhile", () => {
    renderCheck();

    expect(screen.getByRole("region", { name: "Before closing day 3 of Rockets" })).toHaveFocus();
  });

  it("names the team, the day and the server's reason", () => {
    renderCheck();

    expect(screen.getByText("Rockets cannot close day 3 yet:")).toBeVisible();
    expect(screen.getByText(/Roll the Testing die first/)).toBeVisible();
  });

  it("forces the close only on purpose, and can be cancelled", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    renderCheck({ onConfirm, onCancel });

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Close day 3 anyway" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
