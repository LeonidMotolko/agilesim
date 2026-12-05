import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { SessionsPage } from "./SessionsPage";

vi.mock("../services/api", () => ({
  api: { listSessions: vi.fn(), createSession: vi.fn() },
}));

function renderPage() {
  return render(
    <MemoryRouter>
      <SessionsPage />
    </MemoryRouter>,
  );
}

describe("SessionsPage", () => {
  beforeEach(() => {
    vi.mocked(api.listSessions).mockReset().mockResolvedValue([]);
    vi.mocked(api.createSession)
      .mockReset()
      .mockResolvedValue({} as never);
  });

  it("creates a session with the game settings", async () => {
    renderPage();
    fireEvent.change(screen.getByLabelText("New session name"), { target: { value: "Group 7" } });
    fireEvent.change(screen.getByLabelText("Emergency penalty ($)"), { target: { value: "150" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Cap the refactoring bonus at 6" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Send my typed text to the AI" }));
    fireEvent.click(screen.getByRole("button", { name: "Create session" }));

    await waitFor(() =>
      expect(api.createSession).toHaveBeenCalledWith("Group 7", {
        lead_time_convention: "difference",
        cycle_time_definition: "active",
        emergency_penalty: 150,
        dev_bonus_capped: true,
        ai_free_text: true,
      }),
    );
  });

  it("starts with no penalty and both options off, and refuses a negative penalty", async () => {
    renderPage();

    expect(screen.getByLabelText("Emergency penalty ($)")).toHaveValue(0);
    expect(
      screen.getByRole("checkbox", { name: "Cap the refactoring bonus at 6" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Send my typed text to the AI" }),
    ).not.toBeChecked();
    fireEvent.change(screen.getByLabelText("New session name"), { target: { value: "Group 8" } });
    fireEvent.change(screen.getByLabelText("Emergency penalty ($)"), { target: { value: "-5" } });
    fireEvent.click(screen.getByRole("button", { name: "Create session" }));

    expect(await screen.findByText("Enter 0 or more")).toBeInTheDocument();
    expect(api.createSession).not.toHaveBeenCalled();
  });
});
