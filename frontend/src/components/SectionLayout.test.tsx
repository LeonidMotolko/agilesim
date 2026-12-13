import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { SectionLayout, SectionPlaceholder, useSection, type SectionItem } from "./SectionLayout";

const IDS = ["board", "team", "help"] as const;
type Id = (typeof IDS)[number];

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.search}</p>;
}

function Page({ badge = false }: { badge?: boolean }) {
  const active = useSection(IDS, "board");
  const items: SectionItem<Id>[] = [
    { id: "board", label: "Board" },
    {
      id: "team",
      label: "Team",
      badge: badge ? { text: "Close", label: "your team's day can be closed" } : null,
    },
    { id: "help", label: "Help" },
  ];
  return (
    <SectionLayout items={items} active={active} top={<p>Day 3 of 8</p>}>
      {active === "board" ? <h2>Dice</h2> : null}
      {active === "team" ? <h2>Your team&apos;s day</h2> : null}
      {active === "help" ? <p>Rules without a heading</p> : null}
      <Where />
    </SectionLayout>
  );
}

function renderAt(path: string, badge = false) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Page badge={badge} />
    </MemoryRouter>,
  );
}

describe("SectionLayout", () => {
  it("opens the section of the address, and the fallback for an unknown one", () => {
    const { unmount } = renderAt("/play?view=team");
    expect(screen.getByRole("heading", { name: "Your team's day" })).toBeInTheDocument();
    unmount();

    renderAt("/play?view=nothing");
    expect(screen.getByRole("heading", { name: "Dice" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Board" })).toHaveAttribute("aria-current", "page");
  });

  it("is a labelled navigation with aria-current on the open section only", () => {
    renderAt("/play");

    const nav = screen.getByRole("navigation", { name: "Session sections" });
    const links = within(nav).getAllByRole("link");
    expect(links).toHaveLength(3);
    expect(links.filter((link) => link.getAttribute("aria-current") === "page")).toHaveLength(1);
    // The status bar is there whatever section is open.
    expect(screen.getByText("Day 3 of 8")).toBeInTheDocument();
  });

  it("puts the section into the address and the focus on its heading", async () => {
    renderAt("/play");
    // The first render leaves the focus alone.
    expect(document.body).toHaveFocus();

    fireEvent.click(screen.getByRole("link", { name: "Team" }));

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Your team's day" })).toHaveFocus(),
    );
    expect(screen.getByTestId("where")).toHaveTextContent("?view=team");
    expect(screen.getByRole("link", { name: "Team" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Board" })).not.toHaveAttribute("aria-current");
  });

  it("focuses the section itself when it has no heading", async () => {
    const { container } = renderAt("/play");

    fireEvent.click(screen.getByRole("link", { name: "Help" }));

    await waitFor(() => expect(container.querySelector(".sections-main")).toHaveFocus());
  });

  it("reads a badge out with the section's name and hides the short mark", () => {
    const { container } = renderAt("/play", true);

    expect(
      screen.getByRole("link", { name: "Team, your team's day can be closed" }),
    ).toBeInTheDocument();
    expect(container.querySelector(".nav-badge")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".nav-badge")).toHaveTextContent("Close");
  });

  it("folds into a Sections menu that a choice or Escape closes", async () => {
    renderAt("/play");

    const toggle = screen.getByRole("button", { name: "Sections: Board" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(screen.getByRole("link", { name: "Help" }), { key: "Escape" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveFocus();

    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole("link", { name: "Help" }));
    expect(await screen.findByRole("button", { name: "Sections: Help" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });
});

describe("SectionPlaceholder", () => {
  it("names the section in a heading and says what comes", () => {
    render(<SectionPlaceholder title="Team boards">They appear at the start.</SectionPlaceholder>);

    expect(screen.getByRole("region", { name: "Team boards" })).toHaveTextContent(
      "They appear at the start.",
    );
  });
});
