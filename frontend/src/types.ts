// Types mirroring the FastAPI response payloads.

export type DatasetType = "transactions" | "events" | "campaigns" | "products" | "customers";
export type Severity = "error" | "warning" | "info";
export type Frequency = "D" | "W" | "M";
export type Target = "revenue" | "transactions" | "quantity";

export interface DataIssue {
  severity: Severity;
  code: string;
  dataset: string;
  message: string;
  recommendation: string;
  count?: number | null;
}

export interface InsightsKpis {
  revenue: number | null;
  transactions: number | null;
  avg_order_value: number | null;
  quantity: number | null;
  days: number | null;
  active_days: number | null;
  coverage: number | null;
  avg_daily_revenue: number | null;
  growth_pct: number | null;
  refund_rows: number | null;
  refund_amount: number | null;
  quality_score: number | null;
  monthly_momentum: number | null;
  strongest_month: { period: string; revenue: number; transactions: number } | null;
  strongest_day: WeekdayStat | null;
  weakest_day: WeekdayStat | null;
}

export interface WeekdayStat {
  name: string;
  average: number;
  vs_average: number | null;
}

export interface StoryHighlight {
  title: string;
  value: string;
  detail: string;
  tone: "accent" | "success" | "danger" | "neutral" | "warning" | string;
}

export interface BusinessStory {
  headline: string;
  summary: string;
  highlights: StoryHighlight[];
  watchouts: string[];
  recommendations: string[];
}

export interface InsightBreakdown {
  name: string;
  revenue: number;
  transactions: number;
  share: number | null;
}

export interface InsightsPayload extends BusinessStory {
  session_id: string;
  kpis: InsightsKpis;
  monthly: { period: string; revenue: number; transactions: number }[];
  top_categories: InsightBreakdown[];
  top_channels: InsightBreakdown[];
  top_products: InsightBreakdown[];
  insights: string[];
  notes: string[];
}

export interface DatasetReport {
  dataset_type: DatasetType | string;
  label: string;
  filename?: string;
  file_id?: string;
  rows: number;
  columns: number;
  column_names: string[];
  missing_total: number;
  missing_by_column: Record<string, number>;
  duplicate_rows: number;
  duplicate_keys: number;
  missing_key_values: number;
  key_column: string;
  invalid_timestamps: number;
  invalid_numeric_values: number;
  dropped_rows: number;
  date_range: [string | null, string | null] | null;
  quality_score: number;
  issues: DataIssue[];
}

export interface Relationship {
  source: string;
  source_column: string;
  target: string;
  target_column: string;
  matched: number;
  total: number;
  coverage: number;
  severity: Severity;
  message: string;
  recommendation: string;
}

export interface ValidationResult {
  ready: boolean;
  datasets_present: string[];
  errors_count: number;
  warnings_count: number;
  info_count: number;
  quality_score: number;
  issues: DataIssue[];
  relationships: Relationship[];
  datasets: Record<string, DatasetReport>;
}

export interface DetectionAlternative {
  dataset_type: DatasetType;
  label: string;
  score: number;
  matched_columns: number;
}

export interface SessionFile {
  file_id: string;
  filename: string;
  size_bytes: number;
  detected_type: DatasetType | null;
  confidence: number;
  confident: boolean;
  alternatives: DetectionAlternative[];
  detection_error?: string | null;
  rows?: number;
  columns?: number;
  dataset_type?: DatasetType;
}

export interface SessionPayload {
  session_id: string;
  created_at: string;
  updated_at: string;
  demo: boolean;
  files: SessionFile[];
  mapping: Record<string, DatasetType>;
  validation: ValidationResult;
  upload_warnings?: DataIssue[];
}

export interface Filters {
  product_category?: string | null;
  campaign_channel?: string | null;
  product_id?: string | null;
  campaign_id?: string | null;
}

export interface ForecastConfig {
  target: Target;
  frequency: Frequency;
  horizon: number;
  models: string[];
  refund_treatment: "exclude" | "include";
  missing_policy: "auto" | "zero" | "interpolate" | "drop";
  filters: Filters;
  use_auto_selection: boolean;
}

export interface ModelOption {
  key: string;
  label: string;
  family: string;
  description: string;
  available: boolean;
  unavailable_reason: string;
}

export interface FilterOption {
  value: string;
  label: string;
  transactions: number;
}

export interface FilterOptions {
  product_categories: string[];
  campaign_channels: string[];
  products: FilterOption[];
  campaigns: FilterOption[];
}

export interface OptionItem {
  key: string;
  label: string;
  description?: string;
}

export interface SeriesSummary {
  frequency: Frequency;
  frequency_label: string;
  target: string;
  target_label: string;
  start: string;
  end: string;
  periods: number;
  observed_periods: number;
  missing_periods: number;
  imputed_periods: number;
  outlier_count: number;
  row_count_used: number;
  refund_rows: number;
  refund_treatment: string;
  missing_policy: string;
  total: number | null;
  mean: number | null;
  median: number | null;
  min: number | null;
  max: number | null;
  std: number | null;
  filters: Record<string, { value: string; rows_removed: number }>;
  season_length: number;
  horizon: number;
  datasets_used?: string[];
}

export interface ConfigureResponse {
  session_id: string;
  config: ForecastConfig;
  options: {
    targets: { key: Target; label: string; available: boolean }[];
    frequencies: { key: Frequency; label: string; horizons: number[]; min_points: number }[];
    horizons: number[];
    horizon_limits: Record<Frequency, number>;
    models: ModelOption[];
    filters: FilterOptions;
    refund_treatments: OptionItem[];
    missing_policies: OptionItem[];
  };
  series: SeriesSummary;
  warnings: DataIssue[];
  sufficiency: {
    level: "ok" | "caution" | "insufficient";
    min_points: number;
    points: number;
    max_safe_horizon: number;
    recommended_horizon: number;
    messages: string[];
  };
  datasets: Record<string, boolean>;
}

export interface Metrics {
  mae: number | null;
  rmse: number | null;
  wape: number | null;
  mape: number | null;
  mase: number | null;
  observations: number;
  mape_note?: string | null;
}

export interface ModelResult {
  key: string;
  label: string;
  family: string;
  status: "ok" | "failed" | "skipped";
  description: string;
  reason?: string;
  metrics?: Metrics | null;
  train_metrics?: Metrics | null;
  params?: Record<string, unknown> | null;
  notes?: string[];
  selected?: boolean;
  selection_reason?: string;
  final_params?: Record<string, unknown> | null;
  final_notes?: string[];
  feature_importance?: { feature: string; importance: number }[] | null;
}

export interface ForecastPoint {
  date: string;
  period_label: string;
  actual: number | null;
  predicted: number | null;
  lower80: number | null;
  upper80: number | null;
  lower95: number | null;
  upper95: number | null;
  type: "historical" | "forecast";
  observed?: boolean;
  imputed?: boolean;
  is_outlier?: boolean;
}

export interface TrendSummary {
  direction: string;
  slope_per_period?: number | null;
  percent_change_per_period?: number | null;
  r_squared?: number | null;
  description: string;
}

export interface SeasonalitySummary {
  detected: boolean;
  lag?: number;
  acf?: number | null;
  description: string;
}

export interface CrossValidationFold {
  fold: number;
  train_periods: number;
  test_periods?: number;
  start?: string;
  end?: string;
  metrics?: Metrics;
  error?: string;
}

export interface ForecastResult {
  generated_at: string;
  target: string;
  target_label: string;
  frequency: Frequency;
  frequency_label: string;
  horizon: number;
  history_points: number;
  split: {
    train_len: number;
    val_len: number;
    test_len: number;
    min_train: number;
    method: string;
  };
  evaluation: {
    method: string;
    random_split_used: boolean;
    test_note: string;
  };
  models: ModelResult[];
  best_model: {
    key: string;
    label: string;
    family: string;
    reason: string;
    metrics: Metrics;
    train_metrics?: Metrics | null;
    params?: Record<string, unknown> | null;
    feature_importance?: { feature: string; importance: number }[] | null;
  };
  baseline_model?: ModelResult | null;
  validation: {
    dates: string[];
    actual: (number | null)[];
    predictions: Record<string, (number | null)[]>;
    best_key: string;
  };
  test_metrics: Metrics | null;
  cross_validation: {
    folds: CrossValidationFold[];
    mean: { wape: number | null; mae: number | null } | null;
    std: { wape: number | null } | null;
    note: string;
  };
  forecast: {
    historical: ForecastPoint[];
    forecast: ForecastPoint[];
    total_predicted: number | null;
    average_per_period: number | null;
    intervals_note: string;
    interval_source: string;
  };
  trend: TrendSummary;
  seasonality: SeasonalitySummary;
  explainability: {
    drivers: string[];
    caveats: string[];
    calendar_effects: {
      note: string;
      detected?: boolean;
      strongest_periods?: { period: string; average: number | null; deviation_pct: number | null }[];
    };
    feature_importance?: { feature: string; importance: number }[] | null;
    model: { key: string; label: string; params?: Record<string, unknown> | null };
  };
  reliability: {
    level: "high" | "medium" | "low";
    score: number;
    reasons: string[];
    summary: string;
  };
  warnings: DataIssue[];
  series_summary: SeriesSummary;
  preprocessing_notes: string[];
  outliers: { date: string; label: string; value: number | null; z_score: number | null }[];
  job_context: {
    session_id: string;
    demo: boolean;
    config: ForecastConfig;
    datasets: Record<
      string,
      {
        filename?: string;
        rows?: number;
        columns?: number;
        quality_score?: number;
        missing_total?: number;
        duplicate_keys?: number;
        date_range?: [string | null, string | null] | null;
      }
    >;
    validation_summary: {
      ready?: boolean;
      quality_score?: number;
      errors_count?: number;
      warnings_count?: number;
      relationships?: Relationship[];
    };
    campaign_context: {
      available: boolean;
      note: string;
      total_overlapping?: number;
      overlapping_campaigns?: {
        channel: string;
        objective: string | null;
        start_date: string | null;
        end_date: string | null;
        expected_uplift: number | null;
      }[];
    };
    preprocessing: {
      notes: string[];
      outliers: { date: string; label: string; value: number | null; z_score: number | null }[];
      filters: Record<string, { value: string; rows_removed: number }>;
      missing_policy: string;
      refund_treatment: string;
      rows_used: number | null;
      refunds: number | null;
    };
  };
  limitations: string[];
  config: ForecastConfig;
  business_summary?: BusinessStory | null;
}

export interface JobLogEntry {
  timestamp: string;
  stage: string;
  message: string;
}

export interface JobPayload {
  job_id: string;
  session_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  stage: string;
  progress: number;
  message: string;
  logs: JobLogEntry[];
  config: ForecastConfig;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
  result?: ForecastResult;
}

export interface PreviewPayload {
  dataset_type: DatasetType;
  total_rows: number;
  columns: string[];
  rows: Record<string, unknown>[];
  note: string;
}

export const DATASET_ORDER: DatasetType[] = [
  "transactions",
  "events",
  "campaigns",
  "products",
  "customers",
];

export const DATASET_LABELS: Record<DatasetType, string> = {
  transactions: "Transactions",
  events: "Events",
  campaigns: "Campaigns",
  products: "Products",
  customers: "Customers",
};

export const DEFAULT_CONFIG: ForecastConfig = {
  target: "revenue",
  frequency: "D",
  horizon: 30,
  models: ["auto"],
  refund_treatment: "exclude",
  missing_policy: "auto",
  filters: {},
  use_auto_selection: true,
};

export const EXPORT_KINDS = [
  {
    kind: "report_pdf",
    title: "Forecast report (PDF)",
    description: "A short, clear summary with key numbers and the forecast table.",
    icon: "PDF",
  },
  {
    kind: "forecast_excel",
    title: "Forecast workbook (Excel)",
    description: "Forecast, metrics, validation and history in one file.",
    icon: "XLSX",
  },
] as const;

export type ExportKind = (typeof EXPORT_KINDS)[number]["kind"];
