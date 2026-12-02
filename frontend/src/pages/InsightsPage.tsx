import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { useApp } from "../state";
import type { ForecastConfig, InsightsPayload, StoryHighlight } from "../types";
import { formatMoney, formatNumber, formatPercent } from "../utils";
import { MonthlyRevenueChart } from "../components/charts";
import {
  Badge,
  Banner,
  Card,
  CardHeader,
  EmptyState,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";

const HORIZONS = [30, 60, 90];

function topRows(rows: InsightsPayload["top_categories"]) {
  const max = Math.max(...rows.map((row) => row.revenue), 1);
  return rows.map((row) => ({ ...row, width: Math.max(4, (row.revenue / max) * 100) }));
}

function toneClass(tone: StoryHighlight["tone"]) {
  return ["accent", "success", "danger", "warning", "neutral"].includes(tone)
    ? `tone-${tone}`
    : "tone-neutral";
}

export function InsightsPage() {
  const { session, config, startTraining, setError, error, job } = useApp();
  const navigate = useNavigate();

  const [insights, setInsights] = useState<InsightsPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [horizon, setHorizon] = useState(config.horizon || 30);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    if (!session?.session_id) {
      setInsights(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    api
      .getInsights(session.session_id)
      .then((payload) => {
        if (!cancelled) setInsights(payload);
      })
      .catch((err) => {
        if (!cancelled) setLoadError(err instanceof ApiError ? err.message : "Could not load insights.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [session?.session_id]);

  const categories = useMemo(() => topRows(insights?.top_categories ?? []), [insights]);
  const channels = useMemo(() => topRows(insights?.top_channels ?? []), [insights]);
  const training = job?.status === "queued" || job?.status === "running";

  const handleTrain = async () => {
    if (!session) return;
    const nextConfig: ForecastConfig = {
      ...config,
      target: "revenue",
      frequency: "D",
      horizon,
      // Every available model is tested on a chronological validation window and
      // the most accurate one is kept automatically.
      models: ["auto"],
      use_auto_selection: true,
      filters: {},
    };
    setStarting(true);
    setError(null);
    try {
      await startTraining(nextConfig);
      navigate("/report");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start training.");
    } finally {
      setStarting(false);
    }
  };

  if (!session) {
    return (
      <div className="page">
        <PageHeader eyebrow="Step 2 · Insights" title="Data insights" />
        <Card>
          <EmptyState
            title="No data loaded"
            description="Upload your datasets first, then this page will show what the numbers mean in plain language."
            action={
              <button type="button" className="button primary" onClick={() => navigate("/upload")}>
                Upload data
              </button>
            }
          />
        </Card>
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        eyebrow="Step 2 · Insights"
        title="What the data says"
        description="A short, plain-language overview of your revenue and sales. No forecasting yet."
        actions={
          <button type="button" className="button secondary" onClick={() => navigate("/upload")}>
            Back to data
          </button>
        }
      />

      {error ? (
        <Banner tone="danger" title="Something needs attention" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      ) : null}

      {loadError ? (
        <Banner tone="danger" title="Could not load insights">
          {loadError}
        </Banner>
      ) : null}

      {loading && !insights ? (
        <Card>
          <Spinner label="Calculating KPIs…" />
        </Card>
      ) : null}

      {insights ? (
        <>
          <div className="stats-row">
            <StatCard label="Total revenue" value={formatMoney(insights.kpis.revenue)} hint="Refunds excluded" tone="accent" />
            <StatCard label="Transactions" value={formatNumber(insights.kpis.transactions)} hint={`${formatNumber(insights.kpis.days)} days of history`} />
            <StatCard label="Average order" value={formatMoney(insights.kpis.avg_order_value)} hint="Revenue per transaction" />
            <StatCard
              label="Last 30 days"
              value={
                insights.kpis.growth_pct === null
                  ? "—"
                  : `${insights.kpis.growth_pct >= 0 ? "+" : ""}${formatPercent(insights.kpis.growth_pct)}`
              }
              hint="Change vs previous 30 days"
              tone={
                insights.kpis.growth_pct === null
                  ? "neutral"
                  : insights.kpis.growth_pct >= 0
                    ? "success"
                    : "danger"
              }
            />
            <StatCard label="Data quality" value={`${insights.kpis.quality_score ?? 0}/100`} hint={`${insights.kpis.active_days ?? 0} active days`} />
          </div>

          <Card className="story-card">
            <h2 className="story-headline">{insights.headline}</h2>
            <p className="story-summary">{insights.summary}</p>
            {insights.highlights.length ? (
              <div className="story-highlights">
                {insights.highlights.map((item) => (
                  <div key={item.title} className={`story-chip ${toneClass(item.tone)}`}>
                    <span className="story-chip-label">{item.title}</span>
                    <span className="story-chip-value">{item.value}</span>
                    <span className="story-chip-detail">{item.detail}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </Card>

          <Card>
            <CardHeader
              title="Monthly revenue"
              subtitle={
                insights.kpis.strongest_month
                  ? `Strongest month: ${insights.kpis.strongest_month.period} at ${formatMoney(insights.kpis.strongest_month.revenue)}.`
                  : undefined
              }
            />
            <MonthlyRevenueChart data={insights.monthly} height={280} />
          </Card>

          <div className="grid grid-2">
            <Card>
              <CardHeader title="What to watch" subtitle="Risks worth knowing before you plan." />
              <ul className="insight-list watchout-list">
                {insights.watchouts.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </Card>

            <Card>
              <CardHeader title="What to do next" subtitle="Simple actions based on the data." />
              <ul className="insight-list action-list">
                {insights.recommendations.map((line, index) => (
                  <li key={index}>{line}</li>
                ))}
              </ul>
            </Card>
          </div>

          <Card>
            <CardHeader title="Top segments" subtitle="Where the revenue comes from." />
            <div className="grid grid-2">
              <div>
                {categories.length ? (
                  <div className="breakdown">
                    <div className="breakdown-label">Product categories</div>
                    {categories.map((row) => (
                      <div className="breakdown-row" key={`cat-${row.name}`}>
                        <span className="breakdown-name">{row.name}</span>
                        <span className="breakdown-track">
                          <span className="breakdown-fill" style={{ width: `${row.width}%` }} />
                        </span>
                        <span className="breakdown-value">{row.share === null ? formatMoney(row.revenue) : formatPercent(row.share, 0)}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
                {!categories.length ? (
                  <p className="muted small">Upload the products dataset to see category insights.</p>
                ) : null}
              </div>
              <div>
                {channels.length ? (
                  <div className="breakdown">
                    <div className="breakdown-label">Campaign channels</div>
                    {channels.map((row) => (
                      <div className="breakdown-row" key={`ch-${row.name}`}>
                        <span className="breakdown-name">{row.name}</span>
                        <span className="breakdown-track">
                          <span className="breakdown-fill breakdown-fill-alt" style={{ width: `${row.width}%` }} />
                        </span>
                        <span className="breakdown-value">{row.share === null ? formatMoney(row.revenue) : formatPercent(row.share, 0)}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
                {!channels.length ? (
                  <p className="muted small">Upload the campaigns dataset to see channel insights.</p>
                ) : null}
              </div>
            </div>
            {insights.notes.length ? (
              <div className="report-note">
                {insights.notes.map((note, index) => (
                  <p key={index} className="muted small">
                    {note}
                  </p>
                ))}
              </div>
            ) : null}
          </Card>

          <Card>
            <CardHeader
              title="Build the forecast"
              subtitle="All available models are trained and compared automatically. The most accurate one is used — no model choice needed."
              actions={<Badge tone="accent">Revenue · daily</Badge>}
            />
            <div className="train-grid">
              <div className="field">
                <span className="field-label">How far ahead?</span>
                <div className="segmented">
                  {HORIZONS.map((value) => (
                    <button
                      type="button"
                      key={value}
                      className={`segment ${horizon === value ? "segment-active" : ""}`}
                      onClick={() => setHorizon(value)}
                    >
                      {value} days
                      <span className="segment-note">{value === 30 ? "default" : "longer"}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <div className="button-row">
              <button type="button" className="button primary" onClick={handleTrain} disabled={starting || training}>
                {starting ? <Spinner label="Starting…" /> : training ? "Training in progress…" : "Train the best model and build the report →"}
              </button>
              <span className="muted small">
                Models are tested on past data only, so the reported accuracy is honest.
              </span>
            </div>
          </Card>
        </>
      ) : null}
    </div>
  );
}
