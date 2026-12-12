import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppRoutes } from "./App";
import { setAuth } from "./services/authStorage";
import { AuthProvider } from "./state/AuthContext";

function renderAt(path: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>,
  );
}

describe("routes", () => {
  beforeEach(() => {
    setAuth(null);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    setAuth(null);
  });

  it("shows the start page with both ways in", () => {
    renderAt("/");

    expect(screen.getByRole("heading", { name: /Kanban board/ })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Join a game" }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "Facilitator sign in" }).length).toBeGreaterThan(0);
  });

  it("sends a signed-out visitor from a facilitator page to the sign-in form", () => {
    renderAt("/sessions");

    expect(screen.getByRole("heading", { name: "Facilitator sign in" })).toBeInTheDocument();
  });

  it("sends a signed-out visitor from the board to the join form", () => {
    renderAt("/play");

    expect(screen.getByRole("heading", { name: "Join a game" })).toBeInTheDocument();
  });

  it("keeps a player out of the facilitator pages", () => {
    setAuth({ token: "t", role: "participant", participant: null, rejoinToken: null });

    renderAt("/sessions");

    expect(screen.getByRole("alert")).toHaveTextContent("do not have access");
  });

  it("links the administration only for an administrator (US-28)", async () => {
    setAuth({ token: "t", role: "facilitator", participant: null, rejoinToken: null });
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve(
          new Response(
            JSON.stringify(
              url.endsWith("/auth/me")
                ? { id: "f1", display_name: "Admin", email: "a@example.com", is_admin: true }
                : [],
            ),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        ),
      ),
    );

    renderAt("/sessions");

    expect(await screen.findByRole("link", { name: "Administration" })).toBeInTheDocument();
  });

  it("shows a not-found page for unknown addresses", () => {
    renderAt("/nowhere");

    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });

  it("gives every page its own browser tab title (WCAG 2.4.2)", () => {
    renderAt("/join");
    expect(document.title).toBe("Join a game – AgileSim");
  });

  it("titles the sign-in page after a redirect from a facilitator page", () => {
    renderAt("/sessions");
    expect(document.title).toBe("Facilitator sign in – AgileSim");
  });
});
