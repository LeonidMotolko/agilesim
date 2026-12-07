/** Test data of a LegoScrum session, shared by the tests of its components (not bundled). */
import type { BacklogItem, ScrumState, ScrumTeam, SprintItem } from "../types/api";

export function backlogItem(overrides: Partial<BacklogItem> = {}): BacklogItem {
  return {
    id: "b1",
    title: "Tower",
    story_points: 3,
    priority: 1,
    status: "open",
    team_id: null,
    sprint: null,
    ...overrides,
  };
}

export function sprintItem(overrides: Partial<SprintItem> = {}): SprintItem {
  return {
    id: "si1",
    item_id: "b1",
    title: "Tower",
    story_points: 3,
    sprint: 1,
    status: "planned",
    note: null,
    ...overrides,
  };
}

export function scrumTeam(overrides: Partial<ScrumTeam> = {}): ScrumTeam {
  return {
    team_id: "t1",
    team_name: "Builders",
    capacity: 4,
    board_url: null,
    items: [],
    velocities: [],
    ...overrides,
  };
}

export function scrumState(overrides: Partial<ScrumState> = {}): ScrumState {
  return {
    sprint_count: 3,
    current_sprint: 1,
    phase: "planning",
    phase_minutes: 3,
    timer_seconds_left: 170,
    paused: false,
    status: "running",
    board_url: null,
    backlog: [],
    teams: [scrumTeam()],
    ...overrides,
  };
}
