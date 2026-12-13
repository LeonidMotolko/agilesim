"""A LegoScrum sprint from the facilitator's side (US-26, US-29, US-30, US-31; UC-03).

The facilitator is the Product Owner: she writes the product backlog, gives the team a capacity,
plans the sprint, runs the phases and reviews the items; the velocity follows from the review.
"""

from playwright.sync_api import Page, expect

from tests.e2e.conftest import Account, add_team, open_section, unique

ITEMS = (("Tower", "3"), ("Bridge", "5"), ("Garden", "2"))


def test_a_sprint_of_legoscrum(page: Page, facilitator: Account) -> None:
    # --- a LegoScrum session with three sprints (US-26) ---
    name = unique("Scrum")
    page.get_by_label("Game", exact=True).select_option("legoscrum")
    expect(page.get_by_label("Sprints", exact=True)).to_have_value("3")
    page.get_by_label("New session name").fill(name)
    page.get_by_role("button", name="Create session").click()
    page.get_by_role("link", name=name).click()
    expect(page.get_by_role("heading", name=name)).to_be_visible()
    start = page.get_by_role("button", name="Start sprint 1")
    expect(start).to_be_disabled()

    # --- the product backlog: three items with story points ---
    open_section(page, "Backlog")
    for title, points in ITEMS:
        page.get_by_label("Item title").fill(title)
        page.get_by_label("Story points", exact=True).select_option(points)
        page.get_by_role("button", name="Add item").click()
        expect(page.get_by_role("rowheader", name=title)).to_be_visible()

    # --- one team with a capacity of 2 items ---
    team = unique("Builders")
    add_team(page, team)
    page.get_by_label(f"Capacity of {team}").fill("2")
    page.get_by_role("button", name="Set capacity").click()
    expect(page.get_by_text("No capacity yet")).to_have_count(0)

    # --- the start opens sprint 1 with its planning and the phase timer (US-31) ---
    open_section(page, "Overview")
    expect(start).to_be_enabled()
    start.click()
    expect(page.get_by_role("button", name="Next phase: Sprinting")).to_be_visible()
    expect(page.get_by_text("Sprint 1 of 3")).to_be_visible()
    expect(page.get_by_role("timer")).to_be_visible()

    # --- planning: the two most important items go in, a third is refused (US-29) ---
    open_section(page, "Sprint")
    add = page.get_by_role("button", name=f"Add to the sprint of {team}")
    add.click()
    expect(page.get_by_text("1 of 2 items, 3 points")).to_be_visible()
    add.click()
    expect(page.get_by_text("2 of 2 items, 8 points")).to_be_visible()
    add.click()
    expect(page.get_by_role("alert").filter(has_text="Capacity 2 reached")).to_be_visible()

    # --- sprinting, then the review: Tower accepted, Bridge rejected with a note ---
    open_section(page, "Overview")
    page.get_by_role("button", name="Next phase: Sprinting").click()
    page.get_by_role("button", name="Next phase: Review").click()
    open_section(page, "Sprint")
    expect(page.get_by_role("heading", name="Sprint 1 review")).to_be_visible()
    page.get_by_role("button", name="Accept Tower").click()
    expect(page.get_by_text("Accepted so far: 3 points")).to_be_visible()
    page.get_by_label("Note for Bridge").fill("The roof is missing")
    page.get_by_role("button", name="Reject Bridge").click()

    # --- the velocity of the sprint: 3 of 8 planned points (US-30) ---
    velocity = page.locator("section.panel").filter(
        has=page.get_by_role("heading", name="Velocity", exact=True)
    )
    cells = velocity.get_by_role("row").filter(has_text=team).get_by_role("cell")
    expect(cells.nth(0)).to_have_text("1")  # sprint
    expect(cells.nth(1)).to_have_text("8")  # planned points
    expect(cells.nth(2)).to_have_text("3")  # velocity
    expect(cells.nth(4)).to_have_text("The roof is missing")

    # --- the retrospective ends the sprint; sprint 2 starts with its planning ---
    open_section(page, "Overview")
    page.get_by_role("button", name="Next phase: Retrospective").click()
    page.get_by_role("button", name="Next sprint: Planning of sprint 2").click()
    expect(page.get_by_text("Sprint 2 of 3")).to_be_visible()
    expect(page.get_by_role("button", name="Next phase: Sprinting")).to_be_visible()
    open_section(page, "Sprint")
    expect(cells.nth(2)).to_have_text("3")  # the velocity of sprint 1 stays
