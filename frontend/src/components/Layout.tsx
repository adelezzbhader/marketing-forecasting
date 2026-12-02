import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useState, type ReactNode } from "react";
import { useApp } from "../state";
import { Badge } from "./ui";
import { formatPercent, titleCase } from "../utils";

interface Step {
  path: string;
  label: string;
  short: string;
  description: string;
  icon: ReactNode;
}

const STEPS: Step[] = [
  {
    path: "/upload",
    label: "Upload data",
    short: "Data",
    description: "Add CSV or XLSX files",
    icon: "01",
  },
  {
    path: "/insights",
    label: "Insights",
    short: "Insights",
    description: "KPIs and simple trends",
    icon: "02",
  },
  {
    path: "/report",
    label: "Forecast report",
    short: "Report",
    description: "Train and download",
    icon: "03",
  },
];

export function Layout() {
  const { session, job, result, serverOnline, reset } = useApp();
  const location = useLocation();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);

  const ready = Boolean(session?.validation?.ready);
  const currentIndex = STEPS.findIndex((step) => location.pathname.startsWith(step.path));

  const enabled = (index: number): boolean => {
    if (index === 0) return true;
    if (index === 1) return ready;
    return Boolean(result) || Boolean(job);
  };

  const isDone = (index: number): boolean => {
    if (index === 0) return ready;
    if (index === 1) return Boolean(job) || Boolean(result);
    return false;
  };

  const handleReset = () => {
    reset();
    setConfirming(false);
    navigate("/upload");
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 32 32" width="26" height="26">
              <path
                d="M4 24 L11 15 L17 19 L28 6"
                fill="none"
                stroke="currentColor"
                strokeWidth="3"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="28" cy="6" r="2.6" fill="currentColor" />
            </svg>
          </div>
          <div>
            <div className="brand-name">Forecast Studio</div>
            <div className="brand-sub">Marketing ML forecasting</div>
          </div>
        </div>

        <nav className="stepper" aria-label="Workflow">
          {STEPS.map((step, index) => {
            const canOpen = enabled(index);
            const done = isDone(index);
            return canOpen ? (
              <NavLink
                key={step.path}
                to={step.path}
                className={({ isActive }) =>
                  `step ${isActive ? "step-active" : ""} ${done && index < currentIndex ? "step-done" : ""}`
                }
              >
                <span className="step-index">{done ? "✓" : step.icon}</span>
                <span className="step-copy">
                  <span className="step-label">{step.label}</span>
                  <span className="step-description">{step.description}</span>
                </span>
              </NavLink>
            ) : (
              <div key={step.path} className="step step-disabled" title="Complete the previous step first">
                <span className="step-index">{step.icon}</span>
                <span className="step-copy">
                  <span className="step-label">{step.label}</span>
                  <span className="step-description">{step.description}</span>
                </span>
              </div>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          {session ? (
            <div className="session-card">
              <div className="session-row">
                <span className="muted small">Active session</span>
                <Badge tone={session.demo ? "accent" : "success"}>{session.demo ? "Demo data" : "Your data"}</Badge>
              </div>
              <div className="session-id">{session.session_id}</div>
              <div className="session-meta">
                {session.validation?.datasets_present?.length ?? 0} / 5 datasets · quality{" "}
                {session.validation?.quality_score ?? 0}/100
              </div>
              {!confirming ? (
                <button type="button" className="link-button" onClick={() => setConfirming(true)}>
                  Start over with new data
                </button>
              ) : (
                <div className="confirm-row">
                  <span>Delete this session?</span>
                  <button type="button" className="link-button danger" onClick={handleReset}>
                    Yes, reset
                  </button>
                  <button type="button" className="link-button" onClick={() => setConfirming(false)}>
                    Cancel
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="session-card session-empty">
              <span className="muted small">No data loaded yet</span>
              <span className="session-meta">Upload your datasets to begin.</span>
            </div>
          )}
          <a className="docs-link" href="/docs" target="_blank" rel="noreferrer">
            API documentation ↗
          </a>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <span className="topbar-step">{currentIndex >= 0 ? `Step ${currentIndex + 1} of 3` : "Forecasting workspace"}</span>
            {session?.validation?.ready ? (
              <span className="topbar-meta">
                {titleCase(session.validation.datasets_present.join(", "))}
              </span>
            ) : null}
          </div>
          <div className="topbar-right">
            <span className={`server-status ${serverOnline === false ? "offline" : "online"}`}>
              <span className="status-dot" aria-hidden="true" />
              {serverOnline === false ? "API offline" : serverOnline === null ? "Connecting…" : "API online"}
            </span>
            {result ? (
              <span className="topbar-meta">
                Latest run · WAPE {formatPercent(result.best_model?.metrics?.wape)}
              </span>
            ) : null}
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
