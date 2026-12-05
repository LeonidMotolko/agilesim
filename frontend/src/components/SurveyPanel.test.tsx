import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../services/api";
import { saveFile } from "../services/http";
import { SurveyPanel } from "./SurveyPanel";

vi.mock("../services/api", () => ({
  api: { surveyResults: vi.fn(), exportSurvey: vi.fn() },
}));
vi.mock("../services/http", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/http")>()),
  saveFile: vi.fn(),
}));

describe("SurveyPanel", () => {
  beforeEach(() => {
    vi.mocked(api.surveyResults).mockReset();
    vi.mocked(api.exportSurvey).mockReset();
    vi.mocked(saveFile).mockReset();
  });

  it("lists the answers with the means and downloads the CSV (US-25)", async () => {
    vi.mocked(api.surveyResults).mockResolvedValue({
      answers: [
        { display_name: "Anna", pre: 2, post: 4 },
        { display_name: "Boris", pre: 3, post: null },
      ],
      paired: 1,
      mean_pre: 2.5,
      mean_post: 4,
    });
    const file = { blob: new Blob(["display_name,pre,post"]), filename: "survey.csv" };
    vi.mocked(api.exportSurvey).mockResolvedValue(file);
    render(<SurveyPanel sessionId="s1" />);

    const anna = await screen.findByRole("row", { name: /Anna/ });
    expect(
      within(anna)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["2", "4"]);
    const boris = screen.getByRole("row", { name: /Boris/ });
    expect(
      within(boris)
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["3", "–"]);
    expect(screen.getByText(/Paired answers/)).toHaveTextContent(
      "Paired answers: 1. Mean before: 2.50, after: 4.00.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Download the answers (CSV)" }));

    await waitFor(() => expect(saveFile).toHaveBeenCalledWith(file));
    expect(api.exportSurvey).toHaveBeenCalledWith("s1");
  });
});
