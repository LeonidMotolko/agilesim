import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { scrumState } from "../testing/scrumFixtures";
import { BoardLink, BoardLinkPanel, boardUrlProblem } from "./BoardLinkPanel";

vi.mock("../services/api", () => ({ api: { setBoardUrl: vi.fn() } }));

describe("BoardLinkPanel (Q9)", () => {
  beforeEach(() => {
    vi.mocked(api.setBoardUrl).mockReset().mockResolvedValue(scrumState());
  });

  it("accepts https links only", () => {
    expect(boardUrlProblem("https://miro.com/app/board/x")).toBeUndefined();
    expect(boardUrlProblem("http://miro.com")).toBe("Enter a link that starts with https://");
    expect(boardUrlProblem("javascript:alert(1)")).toBe("Enter a link that starts with https://");
    expect(boardUrlProblem(" ")).toBe("Enter the link");
  });

  it("saves the link and refuses a link without https", async () => {
    const onChanged = vi.fn();
    render(<BoardLinkPanel sessionId="s1" boardUrl={null} onChanged={onChanged} />);
    expect(screen.getByRole("heading", { name: "Shared whiteboard (fallback)" })).toBeVisible();
    const input = screen.getByLabelText("Whiteboard link");
    fireEvent.change(input, { target: { value: "http://miro.com/board" } });
    fireEvent.click(screen.getByRole("button", { name: "Save link" }));
    expect(screen.getByText("Enter a link that starts with https://")).toBeInTheDocument();
    expect(api.setBoardUrl).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "https://miro.com/board" } });
    fireEvent.click(screen.getByRole("button", { name: "Save link" }));
    await waitFor(() =>
      expect(api.setBoardUrl).toHaveBeenCalledWith("s1", "https://miro.com/board"),
    );
    expect(onChanged).toHaveBeenCalled();
  });

  it("opens the whiteboard in a new tab", () => {
    render(<BoardLink url="https://miro.com/board" />);

    const link = screen.getByRole("link", { name: "Open the team whiteboard" });
    expect(link).toHaveAttribute("href", "https://miro.com/board");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows no link without https", () => {
    const { container } = render(<BoardLink url="javascript:alert(1)" />);

    expect(container).toBeEmptyDOMElement();
  });
});
