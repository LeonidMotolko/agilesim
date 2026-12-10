import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import type { FacilitatorAdmin, SessionAdmin, Template } from "../types/api";
import { AdminPage } from "./AdminPage";

vi.mock("../services/api", () => ({
  api: {
    authMe: vi.fn(),
    adminFacilitators: vi.fn(),
    setFacilitatorActive: vi.fn(),
    adminSessions: vi.fn(),
    adminParticipants: vi.fn(),
    deleteParticipant: vi.fn(),
    deleteSession: vi.fn(),
    adminTemplates: vi.fn(),
    adminTemplate: vi.fn(),
    editTemplate: vi.fn(),
  },
}));

function account(overrides: Partial<FacilitatorAdmin> = {}): FacilitatorAdmin {
  return {
    id: "f2",
    display_name: "Katja",
    email: "katja@example.com",
    is_active: true,
    is_admin: false,
    created_at: "2026-11-01T10:00:00Z",
    sessions: 3,
    ...overrides,
  };
}

const FINISHED: SessionAdmin = {
  id: "s1",
  name: "Group A",
  join_code: "ABC123",
  status: "finished",
  facilitator_name: "Katja",
  participants: 2,
  created_at: "2026-11-02T10:00:00Z",
};

const FLOW: Template = {
  code: "startup-flow",
  name: "Startup Flow",
  kind: "kanban",
  version: 1,
  stages: ["analysis", "development", "testing"],
  cards: [
    {
      number: 101,
      title: "Sign-up page",
      value: 20,
      is_emergency: false,
      start_stage: "testing",
      work: { analysis: 2, development: 3, testing: 2 },
    },
  ],
  events: [
    {
      code: "marketing_push",
      day: 2,
      title: "Marketing push",
      description: "Pull three more cards.",
      effect: "pull_cards",
    },
  ],
};

describe("AdminPage", () => {
  beforeEach(() => {
    vi.mocked(api.authMe).mockReset().mockResolvedValue({
      id: "f1",
      display_name: "Admin",
      email: "admin@example.com",
      is_admin: true,
    });
    vi.mocked(api.adminFacilitators)
      .mockReset()
      .mockResolvedValue([
        account({ id: "f1", display_name: "Admin", email: "admin@example.com", is_admin: true }),
        account(),
      ]);
    vi.mocked(api.setFacilitatorActive)
      .mockReset()
      .mockResolvedValue(account({ is_active: false }));
    vi.mocked(api.adminSessions)
      .mockReset()
      .mockResolvedValue([FINISHED, { ...FINISHED, id: "s2", name: "Group B", status: "running" }]);
    vi.mocked(api.adminParticipants)
      .mockReset()
      .mockResolvedValue([
        { id: "p1", display_name: "Anna", team_name: "Rockets", survey_answers: 2 },
      ]);
    vi.mocked(api.deleteParticipant).mockReset().mockResolvedValue(null);
    vi.mocked(api.deleteSession).mockReset().mockResolvedValue(null);
    vi.mocked(api.adminTemplates)
      .mockReset()
      .mockResolvedValue([
        {
          code: "startup-flow",
          name: "Startup Flow",
          kind: "kanban",
          version: 1,
          cards: 1,
          events: 1,
          sessions: 4,
        },
      ]);
    vi.mocked(api.adminTemplate).mockReset().mockResolvedValue(FLOW);
    vi.mocked(api.editTemplate)
      .mockReset()
      .mockResolvedValue({ ...FLOW, version: 2 });
  });

  it("saves only the changed card and event of a template as the next version", async () => {
    render(<AdminPage />);

    fireEvent.click(await screen.findByRole("button", { name: "Edit Startup Flow" }));
    const save = await screen.findByRole("button", { name: "Save as version 2" });
    expect(save).toBeDisabled();
    expect(screen.getByText("analysis 2, development 3, testing 2")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Value of ID-101"), { target: { value: "35" } });
    fireEvent.change(screen.getByLabelText("Title of the day 2 event"), {
      target: { value: "Big campaign " },
    });
    fireEvent.click(save);

    await waitFor(() =>
      expect(api.editTemplate).toHaveBeenCalledWith("startup-flow", {
        version: 1,
        cards: [{ number: 101, title: "Sign-up page", value: 35 }],
        events: [
          { code: "marketing_push", title: "Big campaign", description: "Pull three more cards." },
        ],
      }),
    );
    await waitFor(() => expect(api.adminTemplates).toHaveBeenCalledTimes(2));
  });

  it("switches a facilitator off only after a confirmation, never the admin herself", async () => {
    render(<AdminPage />);

    const row = await screen.findByRole("row", { name: /katja@example.com/ });
    await waitFor(() => expect(screen.getByText("That is you")).toBeInTheDocument());
    fireEvent.click(within(row).getByRole("button", { name: "Switch off" }));
    expect(api.setFacilitatorActive).not.toHaveBeenCalled();
    fireEvent.click(within(row).getByRole("button", { name: "Yes, switch off" }));

    await waitFor(() => expect(api.setFacilitatorActive).toHaveBeenCalledWith("f2", false));
  });

  it("deletes a participant's data and only finished sessions", async () => {
    render(<AdminPage />);

    const running = await screen.findByRole("row", { name: /Group B/ });
    expect(within(running).queryByRole("button", { name: "Delete session" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Participants of Group A" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete participant data" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api.deleteParticipant).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete participant data" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete participant data" }));
    await waitFor(() => expect(api.deleteParticipant).toHaveBeenCalledWith("p1"));

    const finished = screen.getByRole("row", { name: /Group A/ });
    fireEvent.click(within(finished).getByRole("button", { name: "Delete session" }));
    fireEvent.click(within(finished).getByRole("button", { name: "Yes, delete session" }));
    await waitFor(() => expect(api.deleteSession).toHaveBeenCalledWith("s1"));
  });
});
