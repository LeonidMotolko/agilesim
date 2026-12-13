import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { setAuth } from "../services/authStorage";
import { AuthProvider } from "../state/AuthContext";
import { backlogItem, scrumState, scrumTeam, sprintItem } from "../testing/scrumFixtures";
import { ScrumPlay, phaseHint } from "./ScrumPlay";

vi.mock("../services/api", () => ({
  api: { teamVersion: vi.fn(), scrumState: vi.fn(), me: vi.fn(), sessionLive: vi.fn() },
}));

const STATE = scrumState({
  phase: "sprinting",
  phase_minutes: 8,
  timer_seconds_left: 300,
  board_url: "https://miro.com/board",
  backlog: [
    backlogItem({ id: "b1", title: "Tower", status: "planned", team_id: "t1", sprint: 1 }),
    backlogItem({ id: "b2", title: "Bridge", story_points: 8, priority: 2 }),
  ],
  teams: [
    scrumTeam({ items: [sprintItem({ title: "Tower" })] }),
    scrumTeam({ team_id: "t2", team_name: "Masons", capacity: 3 }),
  ],
});

function withRouter(page: ReactNode) {
  return (
    <MemoryRouter initialEntries={["/play"]}>
      <AuthProvider>{page}</AuthProvider>
    </MemoryRouter>
  );
}

describe("ScrumPlay", () => {
  beforeEach(() => {
    vi.mocked(api.teamVersion).mockReset().mockResolvedValue({ version: "1.1" });
    vi.mocked(api.scrumState).mockReset().mockResolvedValue(STATE);
    // The live stream never opens unless a test says so: the page polls every second meanwhile.
    vi.mocked(api.sessionLive)
      .mockReset()
      .mockReturnValue(new Promise<never>(() => undefined));
    setAuth({
      token: "t",
      role: "participant",
      participant: {
        id: "p1",
        session_id: "s1",
        team_id: "t1",
        display_name: "Anna",
        role: "player",
      },
      rejoinToken: null,
    });
  });

  afterEach(() => {
    setAuth(null);
  });

  it("shows the phase, the timer, the team's sprint and the whiteboard link", async () => {
    render(
      withRouter(
        <ScrumPlay
          sessionId="s1"
          teamId="t1"
          playerName="Anna"
          rejoinToken={null}
          survey={() => <p>Survey here</p>}
        />,
      ),
    );

    expect(await screen.findByRole("heading", { name: "Your sprint" })).toBeInTheDocument();
    expect(screen.getByText("Playing as Anna in Builders")).toBeInTheDocument();
    expect(screen.getByText("Sprint 1 of 3")).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent("Time left 5:00");
    expect(screen.getByRole("heading", { name: "Sprint 1 backlog" })).toBeInTheDocument();
    expect(screen.getByText("1 of 4 items, 3 points · Sprinting")).toBeInTheDocument();
    expect(screen.getByText("Not reviewed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the team whiteboard" })).toHaveAttribute(
      "href",
      "https://miro.com/board",
    );
    expect(screen.getByRole("link", { name: "Sprint" })).toHaveAttribute("aria-current", "page");

    // The product backlog and the survey have their own sections.
    fireEvent.click(screen.getByRole("link", { name: "Backlog" }));
    expect(await screen.findByRole("rowheader", { name: "Bridge" })).toBeInTheDocument();
    expect(screen.getByRole("timer")).toHaveTextContent(/Time left (5:00|4:59)/);
    fireEvent.click(screen.getByRole("link", { name: "Survey" }));
    expect(await screen.findByText("Survey here")).toBeInTheDocument();
    expect(api.scrumState).toHaveBeenCalledWith("s1", expect.anything());
  });

  it("shows the team's own whiteboard instead of the shared one", async () => {
    vi.mocked(api.scrumState).mockResolvedValue({
      ...STATE,
      teams: [
        scrumTeam({ board_url: "https://miro.com/builders" }),
        scrumTeam({ team_id: "t2", team_name: "Masons", board_url: "https://miro.com/masons" }),
      ],
    });
    render(
      withRouter(<ScrumPlay sessionId="s1" teamId="t1" playerName="Anna" rejoinToken={null} />),
    );

    expect(await screen.findByRole("link", { name: "Open the team whiteboard" })).toHaveAttribute(
      "href",
      "https://miro.com/builders",
    );
  });

  it("follows the session's live stream, says so in the status bar and closes it on unmount", async () => {
    const cancel = vi.fn();
    vi.mocked(api.sessionLive).mockResolvedValue(
      new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            new TextEncoder().encode(
              'event: ready\ndata: {"session_id": "s1", "retry_ms": 3000}\n\n',
            ),
          );
        },
        cancel,
      }),
    );
    const { unmount } = render(
      withRouter(<ScrumPlay sessionId="s1" teamId="t1" playerName="Anna" rejoinToken={null} />),
    );

    expect(await screen.findByText("Live")).toHaveTextContent(
      "Live: changes appear as they happen",
    );
    // One stream for the whole page, the session's.
    expect(api.sessionLive).toHaveBeenCalledTimes(1);
    expect(api.sessionLive).toHaveBeenCalledWith("s1", expect.anything());

    unmount();
    await waitFor(() => expect(cancel).toHaveBeenCalled());
  });

  it("tells the team what to do in each phase", () => {
    expect(phaseHint(scrumState({ phase: "sprinting" }))).toMatch(/whiteboard/);
    expect(phaseHint(scrumState({ status: "finished", phase: null }))).toMatch(/game is over/);
  });
});
