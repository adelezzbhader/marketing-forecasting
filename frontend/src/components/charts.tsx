import { useMemo } from "react";
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ForecastPoint, ForecastResult } from "../types";
import { formatCompactMoney, formatMoney } from "../utils";

const ACTUAL_COLOR = "#2563eb";
const FORECAST_COLOR = "#d97706";
const BAND_80 = "#f59e0b";
const BAND_95 = "#fbbf24";

interface Row {
  label: string;
  actual: number | null;
  predicted: number | null;
  band80: [number, number] | null;
  band95: [number, number] | null;
  kind: "historical" | "forecast";
}

function buildRows(points: ForecastPoint[], includeBands: boolean): Row[] {
  const rows: Row[] = points.map((point) => ({
    label: point.period_label,
    actual: point.actual,
    predicted: point.predicted,
    band80:
      includeBands && point.lower80 !== null && point.upper80 !== null
        ? [point.lower80, point.upper80]
        : null,
    band95:
      includeBands && point.lower95 !== null && point.upper95 !== null
        ? [point.lower95, point.upper95]
        : null,
    kind: point.type,
  }));
  if (!includeBands) return rows;

  // Connect the last historical point to the first forecast point so the lines
  // read as one continuous series without inventing a gap.
  let lastHistorical = -1;
  rows.forEach((row, index) => {
    if (row.kind === "historical" && row.actual !== null) lastHistorical = index;
  });
  if (lastHistorical >= 0 && rows[lastHistorical + 1]?.kind === "forecast") {
    const bridge = rows[lastHistorical].actual;
    rows[lastHistorical] = {
      ...rows[lastHistorical],
      predicted: bridge,
      band80: bridge !== null ? [bridge, bridge] : null,
      band95: bridge !== null ? [bridge, bridge] : null,
    };
  }
  return rows;
}

function ForecastTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: { payload: Row; name?: string; value?: number | [number, number] }[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-title">{label}</div>
      <div className="chart-tooltip-kind">{row.kind === "forecast" ? "Forecast period" : "Historical period"}</div>
      {row.actual !== null ? (
        <div className="chart-tooltip-row">
          <span className="dot dot-actual" /> Actual <strong>{formatMoney(row.actual)}</strong>
        </div>
      ) : null}
      {row.predicted !== null ? (
        <div className="chart-tooltip-row">
          <span className="dot dot-forecast" /> Forecast <strong>{formatMoney(row.predicted)}</strong>
        </div>
      ) : null}
      {row.band80 ? (
        <div className="chart-tooltip-row muted">
          80% range {formatMoney(row.band80[0])} – {formatMoney(row.band80[1])}
        </div>
      ) : null}
      {row.band95 ? (
        <div className="chart-tooltip-row muted">
          95% range {formatMoney(row.band95[0])} – {formatMoney(row.band95[1])}
        </div>
      ) : null}
    </div>
  );
}

export function ForecastChart({
  points,
  height = 380,
  show80 = true,
  show95 = true,
  title,
}: {
  points: ForecastPoint[];
  height?: number;
  show80?: boolean;
  show95?: boolean;
  title?: string;
}) {
  const rows = useMemo(() => buildRows(points, show80 || show95), [points, show80, show95]);
  const firstForecast = rows.find((row) => row.kind === "forecast")?.label;

  return (
    <div className="chart-wrap">
      {title ? <div className="chart-title">{title}</div> : null}
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={rows} margin={{ top: 12, right: 18, bottom: 8, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
          <XAxis
            dataKey="label"
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={{ stroke: "#d1d5db" }}
            minTickGap={42}
            interval="preserveStartEnd"
          />
          <YAxis
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={false}
            width={68}
            tickFormatter={(value: number) => formatCompactMoney(value)}
          />
          <Tooltip content={<ForecastTooltip />} />
          <Legend
            verticalAlign="top"
            height={30}
            iconType="plainline"
            formatter={(value: string) => <span className="chart-legend-label">{value}</span>}
          />
          {show95 ? (
            <Area
              type="monotone"
              dataKey="band95"
              stroke="none"
              fill={BAND_95}
              fillOpacity={0.16}
              name="95% interval"
              isAnimationActive={false}
            />
          ) : null}
          {show80 ? (
            <Area
              type="monotone"
              dataKey="band80"
              stroke="none"
              fill={BAND_80}
              fillOpacity={0.28}
              name="80% interval"
              isAnimationActive={false}
            />
          ) : null}
          {firstForecast ? (
            <ReferenceLine
              x={firstForecast}
              stroke="#9ca3af"
              strokeDasharray="4 4"
              label={{ value: "Forecast starts", position: "insideTopRight", fontSize: 11, fill: "#6b7280" }}
            />
          ) : null}
          <Line
            type="monotone"
            dataKey="actual"
            stroke={ACTUAL_COLOR}
            strokeWidth={2}
            dot={false}
            name="Actual (historical)"
            connectNulls={false}
            isAnimationActive={false}
          />
          <Line
            type="monotone"
            dataKey="predicted"
            stroke={FORECAST_COLOR}
            strokeWidth={2.25}
            strokeDasharray="6 4"
            dot={false}
            name="Model forecast"
            connectNulls={false}
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MonthlyRevenueChart({
  data,
  height = 260,
}: {
  data: { period: string; revenue: number; transactions: number }[];
  height?: number;
}) {
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 8, right: 12, bottom: 8, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
          <XAxis
            dataKey="period"
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={{ stroke: "#d1d5db" }}
            minTickGap={24}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={false}
            width={68}
            tickFormatter={(value: number) => formatCompactMoney(value)}
          />
          <Tooltip
            formatter={(value) => [formatMoney(Number(value)), "Revenue"]}
            labelFormatter={(label) => `Month ${String(label ?? "")}`}
            contentStyle={{ borderRadius: 10, border: "1px solid #e5e7eb", fontSize: 12 }}
          />
          <Bar dataKey="revenue" name="Revenue" fill={ACTUAL_COLOR} radius={[5, 5, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ValidationChart({
  result,
  modelKey,
  height = 300,
}: {
  result: ForecastResult;
  modelKey: string;
  height?: number;
}) {
  const data = useMemo(() => {
    const predictions = result.validation.predictions[modelKey] ?? [];
    return result.validation.dates.map((date, index) => ({
      label: date.slice(0, 10),
      actual: result.validation.actual[index],
      predicted: predictions[index] ?? null,
    }));
  }, [result, modelKey]);

  const modelLabel = result.models.find((model) => model.key === modelKey)?.label ?? modelKey;

  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={height}>
        <ComposedChart data={data} margin={{ top: 8, right: 18, bottom: 8, left: 4 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
          <XAxis
            dataKey="label"
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={{ stroke: "#d1d5db" }}
            minTickGap={36}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "#6b7280" }}
            tickLine={false}
            axisLine={false}
            width={68}
            tickFormatter={(value: number) => formatCompactMoney(value)}
          />
          <Tooltip
            formatter={(value, name) => [formatMoney(Number(value)), String(name ?? "")]}
            labelFormatter={(label) => `Period ${String(label ?? "")}`}
            contentStyle={{ borderRadius: 10, border: "1px solid #e5e7eb", fontSize: 12 }}
          />
          <Legend verticalAlign="top" height={28} />
          <Line
            type="monotone"
            dataKey="actual"
            stroke={ACTUAL_COLOR}
            strokeWidth={2}
            dot={false}
            name="Actual"
            isAnimationActive={false}
          />
          <Line
            type="monotone"
            dataKey="predicted"
            stroke={FORECAST_COLOR}
            strokeWidth={2}
            dot={false}
            name={`${modelLabel} prediction`}
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ReliabilityMeter({ level, score }: { level: string; score: number }) {
  const tone = level === "high" ? "success" : level === "medium" ? "warning" : "danger";
  return (
    <div className={`reliability reliability-${tone}`}>
      <div className="reliability-score">{Math.round(score)}</div>
      <div>
        <div className="reliability-label">{level} reliability</div>
        <div className="reliability-bar">
          <div className={`reliability-fill reliability-fill-${tone}`} style={{ width: `${score}%` }} />
        </div>
        <div className="reliability-note">Combines validation error, horizon length and data gaps.</div>
      </div>
    </div>
  );
}
