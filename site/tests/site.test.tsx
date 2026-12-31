import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ThemeProvider } from "strata-react";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../src/App";
import { FEATURE_COUNTS } from "../src/content/siteData";

afterEach(() => {
  cleanup();
});

function renderAt(path: string) {
  return render(
    <ThemeProvider>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe("strata-agent documentation site", () => {
  it("renders the overview page with snapshot metrics and findings", () => {
    renderAt("/");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/local-first agent platform/i);
    // The tile counts features with code; the strict "passes every clause" count is in its note.
    const withCode = FEATURE_COUNTS.implemented + FEATURE_COUNTS.partial + FEATURE_COUNTS.prototype;
    expect(screen.getByText("Designed features with code")).toBeInTheDocument();
    expect(screen.getByText(`${withCode} / ${FEATURE_COUNTS.total}`)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`${FEATURE_COUNTS.implemented} yet pass every clause of the design`))).toBeInTheDocument();
    const coreBuilt = FEATURE_COUNTS.implemented + FEATURE_COUNTS.partial;
    expect(screen.getByText(new RegExp(`^${coreBuilt} with the core built`))).toBeInTheDocument();
    // The diagram's engine badge gives the same count as the tile.
    expect(screen.getByText(`${withCode}/${FEATURE_COUNTS.total} with code`)).toBeInTheDocument();
    // A measured finding opens the strip, not the status count: the first of all five tiles.
    const strip = screen.getByRole("region", { name: "Recorded snapshot figures" });
    const tiles = within(strip).getAllByText(/^(Two review passes\*|Diagram agent\*|Designed features with code|Evaluation records|PR reviewer shell)$/);
    expect(tiles).toHaveLength(5);
    expect(tiles[0]).toHaveTextContent("Two review passes");
    expect(screen.getByText(/Recent recorded evaluation findings/i)).toBeInTheDocument();
    expect(screen.getByText(/Agentic-coded repository/i)).toBeInTheDocument();
  });

  it("renders the architecture page with feature status table", () => {
    renderAt("/architecture");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Architecture and design boundaries/i);
    expect(screen.getByText("FEAT-RUN-ENGINE")).toBeInTheDocument();
    expect(screen.getByText(/The design against the code/)).toBeInTheDocument();
    expect(screen.getByText("DEC-KEEL-AUTHORED-ARTIFACTS")).toBeInTheDocument();
    expect(screen.getAllByText(/FEAT-DELEGATION-OBO/).length).toBeGreaterThan(0);
  });

  it("renders the code review page with pipeline and tools table", () => {
    renderAt("/review");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/GitHub pull-request code review/i);
    expect(screen.getByText("ReadFile")).toBeInTheDocument();
    expect(screen.getByText("RunCheck")).toBeInTheDocument();
    expect(screen.getByText(/No Bash \/ shell tool/i)).toBeInTheDocument();
  });

  it("renders the evals page with review back-test and harness trials", () => {
    renderAt("/evals");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Evaluations, back-tests, and negative results/i);
    expect(screen.getByText(/88% \(28\)/)).toBeInTheDocument();
    expect(screen.getByText("EVAL-REVIEWBENCH-PASSES", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /SVG drawing/ })).toBeInTheDocument();
    expect(screen.getByText(/Retrospect tool prompt A\/B/i)).toBeInTheDocument();
  });

  it("renders the SVG drawing page with the gallery and experiment tables", () => {
    renderAt("/drawing");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Drawing a picture from a written brief/i);
    expect(screen.getAllByRole("img").length).toBeGreaterThan(20);
    expect(screen.getByText(/Specialist text-to-SVG models against the author agent/i)).toBeInTheDocument();
    expect(screen.getAllByText(/aorta hangs free/i).length).toBeGreaterThanOrEqual(1);
  });

  it("renders the memory page with the trials and live counts", () => {
    renderAt("/memory");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Memory and retrospectives/i);
    expect(screen.getByText("EVAL-RETROSPECT-AB", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("None yet")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Designed but not built/i })).toBeInTheDocument();
  });

  it("renders the process page explaining agentic coding and shared stack", () => {
    renderAt("/process");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/How strata-agent is built/i);
    expect(screen.getByText(/strata-agent is agentic-coded/i)).toBeInTheDocument();
    expect(screen.getAllByText("strata-voice").length).toBeGreaterThanOrEqual(2);
  });
});
