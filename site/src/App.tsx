import { ExternalLink, Moon, Sun } from "lucide-react";
import { Link, NavLink, Route, Routes } from "react-router";
import { IconButton, useColorScheme } from "strata-react";
import { REPO_URL, SNAPSHOT_DATE, STRATA_VOICE_URL } from "./content/siteData";
import { ArchitecturePage } from "./pages/ArchitecturePage";
import { EvalsPage } from "./pages/EvalsPage";
import { DrawingPage } from "./pages/DrawingPage";
import { MemoryPage } from "./pages/MemoryPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ProcessPage } from "./pages/ProcessPage";
import { ReviewPage } from "./pages/ReviewPage";

const NAV_ITEMS = [
  { to: "/", label: "Overview", end: true },
  { to: "/architecture", label: "Architecture" },
  { to: "/review", label: "Code Review" },
  { to: "/drawing", label: "SVG Drawing" },
  { to: "/memory", label: "Memory" },
  { to: "/evals", label: "Evals" },
  { to: "/process", label: "Process" },
];

export function App() {
  const { scheme, setPreference } = useColorScheme();

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `whitespace-nowrap rounded-control px-2.5 py-1.5 type-label transition-state ${
      isActive ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:text-foreground"
    }`;

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="sticky top-0 z-20 border-b border-border bg-card/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          <Link to="/" className="flex items-baseline gap-2">
            <span className="type-heading text-foreground">strata-agent</span>
          </Link>

          <nav className="flex items-center gap-1 overflow-x-auto" aria-label="Main navigation">
            {NAV_ITEMS.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
                {item.label}
              </NavLink>
            ))}
            <a
              href={REPO_URL}
              target="_blank"
              rel="noreferrer"
              className="ml-1 inline-flex items-center gap-1 whitespace-nowrap rounded-control px-2.5 py-1.5 type-label text-muted-foreground transition-state hover:text-foreground"
            >
              GitHub
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
            <div className="ml-1">
              <IconButton
                size="sm"
                variant="ghost"
                icon={scheme === "dark" ? Sun : Moon}
                label={scheme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                onPress={() => setPreference(scheme === "dark" ? "light" : "dark")}
              />
            </div>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8">
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/drawing" element={<DrawingPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/evals" element={<EvalsPage />} />
          <Route path="/process" element={<ProcessPage />} />
        </Routes>

        <footer className="mt-12 rounded-surface border border-border bg-surface-sunken p-4 type-caption text-muted-foreground">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              <strong className="text-foreground">Provenance:</strong> Agentic-coded repository. The Evals, Code Review and SVG
              Drawing pages are generated from the evaluation records and run data (<code className="font-mono">site/scripts/build_data.py</code>);
              their prose was written from those records by Claude, and the earlier page prose was generated with{" "}
              <a href={STRATA_VOICE_URL} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                strata-voice
              </a>{" "}
              from fact lists checked against the repository docs.
            </span>
            <div className="flex items-center gap-3 font-mono">
              <span>snapshot {SNAPSHOT_DATE}</span>
              <a href={REPO_URL} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                Source on GitHub
              </a>
            </div>
          </div>
        </footer>
      </main>
    </div>
  );
}
