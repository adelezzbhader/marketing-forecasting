import { useEffect, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { useApp } from "../state";
import type { BusinessStory, ForecastPoint, StoryHighlight } from "../types";
import {
  formatDate,
  formatDateTime,
  formatMoney,
  formatNumber,
  formatPercent,
  titleCase,
} from "../utils";
import { ForecastChart } from "../components/charts";
import {
  Badge,
  Banner,
  Card,
  CardHeader,
  EmptyState,
  PageHeader,
  ProgressBar,
  Spinner,
  StatCard,
} from "../components/ui";

function toneClass(tone: StoryHighlight["tone"]) {
  return ["accent", "success", "danger", "warning", "neutral"].includes(tone)
    ? `tone-${tone}`
    : "tone-neutral";
}

export function ReportPage() {
  const { result, setResult, job, session, error, setError } = useApp();
  const navigate = useNavigate();

  // Safety net: if a finished job is opened without its result loaded (for
  // example after a page refresh), fetch the result here.
  useEffect(() => {
    if (job?.status !== "succeeded" || result) return;
    let cancelled = false;
    api
      .getResults(job.job_id)
      .then((loaded) => {
        if (!cancelled) setResult(loaded);
      })
      .catch(() => {
        if (!cancelled) setError("Could not load the completed forecast. Try training again.");
      });
    return () => {
      cancelled = true;
    };
  }, [job?.status, job?.job_id, result, setResult, setError]);

  const points = useMemo<ForecastPoint[]>(() => {
    if (!result) return [];
    const history = result.forecast.historical.slice(-90);
    return [...history, ...result.forecast.forecast];
  }, [result]);

  const forecastRows = useMemo(() => result?.forecast.forecast.slice(0, 12) ?? [], [result]);

  const story = useMemo<BusinessStory | null>(() => {
    if (!result) return null;
    if (result.business_summary) return result.business_summary;
    return {
      headline: `Expected ${formatMoney(result.forecast.total_predicted)} over the next ${result.horizon} periods.`,
      summary: `${result.best_model.label} produced the most accurate forecast with a validation error of ${formatPercent(
        result.best_model.metrics.wape,
      )}. The average expected revenue is ${formatMoney(result.forecast.average_per_period)} per period.`,
      highlights: [
        {
          title: "Expected total",
          value: formatMoney(result.forecast.total_predicted),
          detail: `next ${result.horizon} periods`,
          tone: "accent",
        },
        {
          title: "Best model",
          value: result.best_model.label,
          detail: `validation error ${formatPercent(result.best_model.metrics.wape)}`,
          tone: "accent",
        },
      ],
      watchouts: result.warnings.slice(0, 2).map((warning) => warning.message),
      recommendations: ["Re-run the forecast as new sales arrive so the plan stays current."],
    };
  }, [result]);

  const comparison = useMemo(() => {
    if (!result) return [];
    return [...result.models]
      .filter((model) => model.status === "ok" && model.metrics)
      .sort((a, b) => (a.metrics?.wape ?? Infinity) - (b.metrics?.wape ?? Infinity))
      .slice(0, 5);
  }, [result]);

  if (!job && !result) {
    return (
      <div className="page">
        <PageHeader eyebrow="Step 3 · Report" title="Forecast report" />
        <Card>
          <EmptyState
            title="No forecast yet"
            description="Review the data insights, then build the forecast. The report will appear here."
            action={
              <button type="button" className="button primary" onClick={() => navigate("/insights")}>
                Go to insights
              </button>
            }
          />
        </Card>
      </div>
    );
  }

  const running = job?.status === "queued" || job?.status === "running";
  const failed = job?.status === "failed";
  const jobId = job?.job_id;

  return (
    <div className="page">
      <PageHeader
        eyebrow="Step 3 · Report"
        title="Forecast report"
        description={
          result
            ? `${result.target_label} · ${result.frequency_label} · next ${result.horizon} periods`
            : "Training and comparing every available model on your data."
        }
        actions={
          result && jobId ? (
            <div className="button-row">
              <a className="button primary" href={api.exportUrl(jobId, "report_pdf")} download>
                Download PDF
              </a>
              <a className="button secondary" href={api.exportUrl(jobId, "forecast_excel")} download>
                Download Excel
              </a>
            </div>
          ) : undefined
        }
      />

      {error ? (
        <Banner tone="danger" title="Something needs attention" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      ) : null}

      {running ? (
        <Card>
          <CardHeader
            title="Training in progress"
            subtitle={job?.message}
            actions={<Badge tone="accent" dot>{titleCase(job?.status ?? "running")}</Badge>}
          />
          <ProgressBar value={job?.progress ?? 0} label={job?.stage ?? "Starting"} />
          <p className="muted small">
            Started {formatDateTime(job?.started_at ?? job?.created_at)}. This page updates automatically.
          </p>
          <div className="log-panel">
            {(job?.logs ?? []).slice(-5).map((entry, index) => (
              <div className="log-row" key={`${entry.timestamp}-${index}`}>
                <span className="log-time">{entry.timestamp.slice(11, 19)}</span>
                <span className="log-stage">{entry.stage}</span>
                <span className="log-message">{entry.message}</span>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {failed ? (
        <Card>
          <Banner tone="danger" title="Training failed">
            {job?.error ?? job?.message}
          </Banner>
          <div className="button-row">
            <button type="button" className="button primary" onClick={() => navigate("/insights")}>
              Back to insights
            </button>
            <button type="button" className="button ghost" onClick={() => navigate("/upload")}>
              Review data
            </button>
          </div>
        </Card>
      ) : null}

      {job?.status === "succeeded" && !result ? (
        <Card>
          <Spinner label="Loading the completed forecast…" />
        </Card>
      ) : null}

      {result && story ? (
        <>
          <Card className="story-card">
            <div className="story-topline">
              <Badge tone="accent">{result.best_model.label}</Badge>
              <Badge
                tone={
                  result.reliability.level === "high"
                    ? "success"
                    : result.reliability.level === "medium"
                      ? "warning"
                      : "danger"
                }
              >
                {titleCase(result.reliability.level)} confidence
              </Badge>
              <span className="muted small">
                Best of {result.models.filter((model) => model.status === "ok").length} tested models
              </span>
            </div>
            <h2 className="story-headline">{story.headline}</h2>
            <p className="story-summary">{story.summary}</p>
            {story.highlights.length ? (
              <div className="story-highlights">
                {story.highlights.map((item) => (
                  <div key={item.title} className={`story-chip ${toneClass(item.tone)}`}>
                    <span className="story-chip-label">{item.title}</span>
                    <span className="story-chip-value">{item.value}</span>
                    <span className="story-chip-detail">{item.detail}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </Card>

          <div className="stats-row">
            <StatCard label="Forecast total" value={formatMoney(result.forecast.total_predicted)} hint={`Next ${result.horizon} periods`} tone="accent" />
            <StatCard label="Average / period" value={formatMoney(result.forecast.average_per_period)} hint={result.frequency_label} />
            <StatCard label="Validation error" value={formatPercent(result.best_model.metrics.wape)} hint="Lower is better" tone="success" />
            <StatCard
              label="Holdout error"
              value={result.test_metrics ? formatPercent(result.test_metrics.wape) : "—"}
              hint={result.test_metrics ? "Untouched final block" : "Not enough data"}
            />
            <StatCard
              label="History"
              value={formatNumber(result.history_points)}
              hint={`${formatDate(result.series_summary.start)} → ${formatDate(result.series_summary.end)}`}
            />
          </div>

          <Card>
            <CardHeader title="Actuals and forecast" subtitle="The dashed line is the forecast. Shaded bands show uncertainty." />
            <ForecastChart points={points} height={340} show80 show95 />
          </Card>

          <div className="grid grid-3">
            <Card className="story-block">
              <CardHeader title="Highlights" />
              <ul className="insight-list highlight-list">
                {story.highlights.map((item) => (
                  <li key={item.title}>
                    <strong>{item.title}:</strong> {item.value} — {item.detail}
                  </li>
                ))}
              </ul>
            </Card>
            <Card className="story-block">
              <CardHeader title="What to watch" />
              <ul className="insight-list watchout-list">
                {story.watchouts.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </Card>
            <Card className="story-block">
              <CardHeader title="Recommended actions" />
              <ul className="insight-list action-list">
                {story.recommendations.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </Card>
          </div>

          <div className="grid grid-2">
            <Card>
              <CardHeader title="Reliability" subtitle={`${titleCase(result.reliability.level)} · score ${result.reliability.score}/100`} />
              <p className="muted small">{result.reliability.summary}</p>
              <div className="report-note">
                {result.reliability.reasons.slice(0, 4).map((reason, index) => (
                  <p key={index} className="muted small">
                    • {reason}
                  </p>
                ))}
              </div>
              <p className="muted small">{result.forecast.intervals_note}</p>
            </Card>

            <Card>
              <CardHeader title="How the models compared" subtitle="Validation accuracy on past data. Lower error is better." />
              <div className="table-scroll">
                <table className="data-table compact-table">
                  <thead>
                    <tr>
                      <th>Model</th>
                      <th className="numeric">Error</th>
                      <th className="numeric">Selected</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.map((model) => (
                      <tr key={model.key} className={model.selected ? "selected-row" : undefined}>
                        <td>{model.label}</td>
                        <td className="numeric">{formatPercent(model.metrics?.wape)}</td>
                        <td className="numeric">{model.selected ? "Yes" : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader
              title="Forecast detail"
              subtitle={`First ${forecastRows.length} of ${result.forecast.forecast.length} periods. The Excel download has the full table.`}
            />
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Period</th>
                    <th className="numeric">Forecast</th>
                    <th className="numeric">80% low</th>
                    <th className="numeric">80% high</th>
                    <th className="numeric">95% low</th>
                    <th className="numeric">95% high</th>
                  </tr>
                </thead>
                <tbody>
                  {forecastRows.map((row) => (
                    <tr key={row.date}>
                      <td>{row.period_label}</td>
                      <td className="numeric">{formatMoney(row.predicted)}</td>
                      <td className="numeric">{formatMoney(row.lower80)}</td>
                      <td className="numeric">{formatMoney(row.upper80)}</td>
                      <td className="numeric">{formatMoney(row.lower95)}</td>
                      <td className="numeric">{formatMoney(row.upper95)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card>
            <CardHeader title="Notes" subtitle="Read these before using the forecast." />
            <ul className="insight-list">
              {result.warnings.slice(0, 3).map((warning, index) => (
                <li key={`warn-${index}`}>{warning.message}</li>
              ))}
              {result.limitations.slice(0, 3).map((limitation, index) => (
                <li key={`limit-${index}`}>{limitation}</li>
              ))}
              {result.explainability.caveats.slice(0, 2).map((caveat, index) => (
                <li key={`caveat-${index}`}>{caveat}</li>
              ))}
            </ul>
          </Card>

          <div className="action-bar">
            <div>
              <strong>Download the report</strong>
              <span className="muted small"> A colored PDF dashboard and a full Excel workbook.</span>
            </div>
            <div className="button-row">
              {jobId ? (
                <>
                  <a className="button primary" href={api.exportUrl(jobId, "report_pdf")} download>
                    Download PDF
                  </a>
                  <a className="button secondary" href={api.exportUrl(jobId, "forecast_excel")} download>
                    Download Excel
                  </a>
                </>
              ) : null}
              <button type="button" className="button ghost" onClick={() => navigate("/insights")}>
                Train again
              </button>
            </div>
          </div>

          <p className="muted small">
            Session {session?.session_id ?? result.job_context.session_id} · generated {formatDateTime(result.generated_at)}
          </p>
        </>
      ) : null}
    </div>
  );
}
