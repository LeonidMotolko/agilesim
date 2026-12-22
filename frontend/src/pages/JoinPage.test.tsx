import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { AuthProvider } from "../state/AuthContext";
import { JoinPage } from "./JoinPage";

vi.mock("../services/api", () => ({ api: { teamsByJoinCode: vi.fn(), join: vi.fn() } }));

describe("JoinPage", () => {
  it("tells a player what is stored before the consent", async () => {
    vi.mocked(api.teamsByJoinCode).mockResolvedValue([
      { id: "t1", session_id: "s1", name: "Rockets" },
    ]);
    render(
      <MemoryRouter>
        <AuthProvider>
          <JoinPage />
        </AuthProvider>
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("Join code"), { target: { value: "ABC234" } });
    fireEvent.click(screen.getByRole("button", { name: "Find my game" }));

    expect(await screen.findByText("What is stored about you")).toBeInTheDocument();
    expect(screen.getByText(/Taking part is voluntary/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /I agree/ })).not.toBeChecked();
  });
});
