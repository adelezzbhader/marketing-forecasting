import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { useApp } from "../state";
import { DATASET_LABELS, DATASET_ORDER, type DatasetType } from "../types";
import { formatBytes, formatNumber } from "../utils";
import {
  Badge,
  Banner,
  Card,
  CardHeader,
  EmptyState,
  IssueList,
  PageHeader,
  Spinner,
  StatCard,
} from "../components/ui";

const MAX_FILE_MB = 300;
const ACCEPTED = [".csv", ".xlsx"];

const REQUIRED_COLUMNS: Record<DatasetType, string> = {
  transactions: "timestamp, gross_revenue",
  events: "timestamp, event_type",
  campaigns: "campaign_id, channel",
  products: "product_id, category",
  customers: "customer_id, signup_date",
};

const DATASET_DESCRIPTIONS: Record<DatasetType, string> = {
  transactions: "Sales, revenue, quantities and refunds. Required.",
  events: "Behavioural events used as context only.",
  campaigns: "Campaign channels and objectives.",
  products: "Catalogue for category and product views.",
  customers: "Customer attributes. Never exported.",
};

function fileExtension(name: string): string {
  const index = name.lastIndexOf(".");
  return index >= 0 ? name.slice(index + 1).toUpperCase() : "FILE";
}

export function UploadPage() {
  const { session, setSession, setError, error, reset } = useApp();
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement | null>(null);

  const [pending, setPending] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [savingMapping, setSavingMapping] = useState(false);
  const [mappingDraft, setMappingDraft] = useState<Record<string, DatasetType | "">>({});

  useEffect(() => {
    if (!session) {
      setMappingDraft({});
      return;
    }
    const draft: Record<string, DatasetType | ""> = {};
    session.files.forEach((file) => {
      draft[file.file_id] = session.mapping[file.file_id] ?? "";
    });
    setMappingDraft(draft);
  }, [session]);

  const usedTypes = useMemo(() => {
    const used: Partial<Record<DatasetType, string>> = {};
    Object.entries(mappingDraft).forEach(([fileId, dtype]) => {
      if (dtype) used[dtype] = fileId;
    });
    return used;
  }, [mappingDraft]);

  const addFiles = (incoming: FileList | File[]) => {
    setError(null);
    const list = Array.from(incoming);
    const accepted: File[] = [];
    for (const file of list) {
      const lower = file.name.toLowerCase();
      if (!ACCEPTED.some((extension) => lower.endsWith(extension))) {
        setError(`"${file.name}" is not a CSV or XLSX file.`);
        continue;
      }
      if (file.size > MAX_FILE_MB * 1024 * 1024) {
        setError(`"${file.name}" is larger than the ${MAX_FILE_MB} MB limit.`);
        continue;
      }
      accepted.push(file);
    }
    setPending((current) => [...current, ...accepted].slice(0, 5));
  };

  const handleUpload = async () => {
    if (!pending.length) return;
    setUploading(true);
    setError(null);
    try {
      const result = await api.upload(pending);
      setSession(result);
      setPending([]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed. Please try again.");
    } finally {
      setUploading(false);
    }
  };

  const handleDemo = async () => {
    setLoadingDemo(true);
    setError(null);
    try {
      const result = await api.loadDemo();
      setSession(result);
      setPending([]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the bundled datasets.");
    } finally {
      setLoadingDemo(false);
    }
  };

  const handleMapping = async (fileId: string, value: string) => {
    if (!session) return;
    const next: Record<string, DatasetType | ""> = { ...mappingDraft, [fileId]: value as DatasetType | "" };
    setMappingDraft(next);
    setSavingMapping(true);
    setError(null);
    try {
      const mapping: Record<string, DatasetType | null> = {};
      Object.entries(next).forEach(([id, dtype]) => {
        mapping[id] = dtype || null;
      });
      setSession(await api.updateMapping(session.session_id, mapping));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update the dataset mapping.");
    } finally {
      setSavingMapping(false);
    }
  };

  const validation = session?.validation;
  const ready = Boolean(validation?.ready);

  return (
    <div className="page">
      <PageHeader
        eyebrow="Step 1 · Data"
        title="Upload your data"
        description="Upload the marketing datasets (CSV or XLSX). We validate them, then show simple KPIs and insights."
        actions={
          session ? (
            <button type="button" className="button secondary" onClick={reset}>
              Start over
            </button>
          ) : undefined
        }
      />

      {error ? (
        <Banner tone="danger" title="Something needs attention" onDismiss={() => setError(null)}>
          {error}
        </Banner>
      ) : null}

      <div className="grid grid-2">
        <Card>
          <CardHeader title="Add data files" subtitle="Up to five files, 300 MB each. Transactions are required." />
          <div
            className={`dropzone ${dragging ? "dropzone-active" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              addFiles(event.dataTransfer.files);
            }}
            onClick={() => inputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") inputRef.current?.click();
            }}
          >
            <div className="dropzone-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="30" height="30">
                <path
                  d="M12 16V4m0 0L7 9m5-5 5 5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div>
              <strong>Drop CSV or XLSX files here</strong>
              <p className="muted">or click to browse.</p>
            </div>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept=".csv,.xlsx"
              className="visually-hidden"
              onChange={(event) => {
                if (event.target.files) addFiles(event.target.files);
                event.target.value = "";
              }}
            />
          </div>

          {pending.length ? (
            <ul className="pending-list">
              {pending.map((file) => (
                <li key={`${file.name}-${file.size}`}>
                  <span className="pending-name">{file.name}</span>
                  <span className="muted small">{formatBytes(file.size)}</span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Remove ${file.name}`}
                    onClick={() => setPending((current) => current.filter((item) => item !== file))}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          <div className="button-row">
            <button
              type="button"
              className="button primary"
              disabled={!pending.length || uploading}
              onClick={handleUpload}
            >
              {uploading ? <Spinner label="Uploading…" /> : `Upload ${pending.length || ""} file${pending.length === 1 ? "" : "s"}`}
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={handleDemo}
              disabled={loadingDemo || uploading}
            >
              {loadingDemo ? <Spinner label="Loading demo…" /> : "Use demo data"}
            </button>
          </div>
        </Card>

        <Card>
          <CardHeader title="Expected files" subtitle="Automatic detection uses the filename and columns. You can correct it below." />
          <div className="guide-table">
            {DATASET_ORDER.map((dataset) => (
              <div className="guide-row" key={dataset}>
                <div className="guide-name">
                  {DATASET_LABELS[dataset]}
                  {dataset === "transactions" ? <Badge tone="accent">Required</Badge> : <Badge>Optional</Badge>}
                </div>
                <div className="guide-required">{REQUIRED_COLUMNS[dataset]}</div>
                <div className="muted small">{DATASET_DESCRIPTIONS[dataset]}</div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      {!session ? (
        <Card>
          <EmptyState
            title="No data loaded yet"
            description="Upload your files or use the bundled demo data to see the dashboard."
            action={
              <button type="button" className="button primary" onClick={handleDemo}>
                Use demo data
              </button>
            }
          />
        </Card>
      ) : (
        <>
          <Card>
            <CardHeader
              title="Uploaded files"
              subtitle="Check that each file is mapped to the right dataset."
              actions={savingMapping ? <Spinner label="Saving…" /> : null}
            />
            <div className="file-list">
              {session.files.map((file) => {
                const mapped = mappingDraft[file.file_id] || "";
                return (
                  <div className="file-row" key={file.file_id}>
                    <div className="file-icon">{fileExtension(file.filename)}</div>
                    <div className="file-main">
                      <div className="file-name">{file.filename}</div>
                      <div className="file-meta">
                        {formatBytes(file.size_bytes)}
                        {file.rows !== undefined ? ` · ${formatNumber(file.rows)} rows` : ""}
                      </div>
                      {!mapped ? <div className="file-error">Not mapped — choose a dataset.</div> : null}
                    </div>
                    <div className="file-conf">
                      <Badge tone={file.confident ? "success" : "warning"}>
                        {Math.round((file.confidence ?? 0) * 100)}% match
                      </Badge>
                    </div>
                    <select
                      className="select"
                      value={mapped}
                      disabled={savingMapping}
                      onChange={(event) => void handleMapping(file.file_id, event.target.value)}
                      aria-label={`Dataset mapping for ${file.filename}`}
                    >
                      <option value="">— Not mapped —</option>
                      {DATASET_ORDER.map((dataset) => (
                        <option
                          key={dataset}
                          value={dataset}
                          disabled={Boolean(usedTypes[dataset] && usedTypes[dataset] !== file.file_id)}
                        >
                          {DATASET_LABELS[dataset]}
                          {usedTypes[dataset] && usedTypes[dataset] !== file.file_id ? " (already mapped)" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                );
              })}
            </div>
          </Card>

          {validation ? (
            <Card>
              <CardHeader
                title="Data check"
                subtitle="Your original files are never modified."
                actions={
                  <Badge tone={ready ? "success" : "danger"} dot>
                    {ready ? "Ready" : "Needs attention"}
                  </Badge>
                }
              />
              <div className="stats-row">
                <StatCard label="Quality" value={`${validation.quality_score}/100`} tone={validation.quality_score >= 80 ? "success" : validation.quality_score >= 55 ? "warning" : "danger"} />
                <StatCard label="Datasets" value={`${validation.datasets_present.length} / 5`} />
                <StatCard label="Errors" value={validation.errors_count} tone={validation.errors_count ? "danger" : "success"} />
                <StatCard label="Warnings" value={validation.warnings_count} tone={validation.warnings_count ? "warning" : "success"} />
              </div>

              {validation.issues.length ? (
                <div className="section">
                  <h3 className="section-title">Issues to review</h3>
                  <IssueList issues={validation.issues} limit={6} />
                </div>
              ) : null}
            </Card>
          ) : null}

          <div className="action-bar">
            <div>
              <strong>{ready ? "Data is ready." : "Fix the data errors to continue."}</strong>
              <span className="muted small">
                {ready ? " Next: simple KPIs and insights." : " Transactions must include timestamp and gross_revenue."}
              </span>
            </div>
            <button
              type="button"
              className="button primary"
              // Stay disabled while a demo/upload request is in flight: that
              // response replaces the session, so navigating early would load
              // insights for the old data.
              disabled={!ready || loadingDemo || uploading}
              onClick={() => navigate("/insights")}
            >
              Continue to insights →
            </button>
          </div>
        </>
      )}
    </div>
  );
}
