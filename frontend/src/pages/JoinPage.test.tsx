import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { ApiError } from "../services/http";
import { AuthProvider } from "../state/AuthContext";
import { JoinPage } from "./JoinPage";

vi.mock("../services/api", () => ({ api: { teamsByJoinCode: vi.fn(), join: vi.fn() } }));

function renderPage() {
  render(
    <MemoryRouter>
      <AuthProvider>
        <JoinPage />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("JoinPage", () => {
  it("says what to do about a code that no game has", async () => {
    vi.mocked(api.teamsByJoinCode).mockRejectedValue(new ApiError(404, "not_found", "No session"));
    renderPage();
    fireEvent.change(screen.getByLabelText("Join code"), { target: { value: "ZZZZZ9" } });
    fireEvent.click(screen.getByRole("button", { name: "Find my game" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No game has this code. Check its six characters with your facilitator.",
    );
  });

  it("tells a player what is stored before the consent", async () => {
    vi.mocked(api.teamsByJoinCode).mockResolvedValue([
      { id: "t1", session_id: "s1", name: "Rockets" },
    ]);
    renderPage();
    fireEvent.change(screen.getByLabelText("Join code"), { target: { value: "ABC234" } });
    fireEvent.click(screen.getByRole("button", { name: "Find my game" }));

    expect(await screen.findByText("What is stored about you")).toBeInTheDocument();
    expect(screen.getByText(/Taking part is voluntary/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /I agree/ })).not.toBeChecked();
  });
});
