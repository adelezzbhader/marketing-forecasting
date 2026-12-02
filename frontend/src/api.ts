import type {
  ConfigureResponse,
  DatasetType,
  ForecastConfig,
  ForecastResult,
  InsightsPayload,
  JobPayload,
  PreviewPayload,
  SessionPayload,
  ValidationResult,
} from "./types";

const BASE_URL: string = import.meta.env.VITE_API_BASE_URL ?? "";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function friendlyStatusMessage(status: number, fallback: string): string {
  if (status === 0) {
    return "Could not reach the forecasting server. Start it with: cd backend; python -m uvicorn app.main:app --host 127.0.0.1 --port 8000";
  }
  if (status === 500) {
    return "The forecasting server hit an internal error. Check the terminal running the backend for the full traceback, then try again.";
  }
  if (status === 404) {
    return "The requested session or job no longer exists. Upload the datasets again to start a new session.";
  }
  return fallback || `Request failed with status ${status}`;
}

async function parseError(response: Response): Promise<string> {
  let raw = "";
  try {
    raw = await response.text();
  } catch {
    return friendlyStatusMessage(response.status, response.statusText);
  }

  if (raw) {
    try {
      const data = JSON.parse(raw) as {
        detail?: unknown;
        message?: unknown;
      };
      if (typeof data?.detail === "string" && data.detail.trim()) {
        return data.detail;
      }
      if (Array.isArray(data?.detail)) {
        const details = data.detail
          .map((item: { loc?: (string | number)[]; msg?: string }) =>
            item?.msg ? `${(item.loc ?? []).slice(1).join(".") || "input"}: ${item.msg}` : "Invalid input",
          )
          .join("; ");
        if (details) return details;
      }
      if (typeof data?.message === "string" && data.message.trim()) {
        return data.message;
      }
    } catch {
      // Not JSON. Plain-text proxy/server errors are handled below.
      const text = raw.trim();
      if (text && text.length < 300 && !/^internal server error$/i.test(text)) {
        return text;
      }
    }
  }

  return friendlyStatusMessage(response.status, response.statusText);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, init);
  } catch {
    throw new ApiError(
      "Could not reach the forecasting server. Make sure the backend is running on port 8000.",
      0,
    );
  }
  if (!response.ok) {
    throw new ApiError(await parseError(response), response.status);
  }
  return (await response.json()) as T;
}

function jsonInit(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const api = {
  health(): Promise<{ status: string; version: string; frontend_built: boolean }> {
    return request("/api/health");
  },

  loadDemo(): Promise<SessionPayload> {
    return request("/api/demo", { method: "POST" });
  },

  upload(files: File[]): Promise<SessionPayload> {
    const form = new FormData();
    files.forEach((file) => form.append("files", file, file.name));
    return request("/api/upload", { method: "POST", body: form });
  },

  getSession(sessionId: string): Promise<SessionPayload> {
    return request(`/api/sessions/${encodeURIComponent(sessionId)}`);
  },

  updateMapping(sessionId: string, mapping: Record<string, DatasetType | null>): Promise<SessionPayload> {
    return request(`/api/sessions/${encodeURIComponent(sessionId)}/mapping`, jsonInit({ mapping }));
  },

  getValidation(sessionId: string): Promise<ValidationResult> {
    return request(`/api/sessions/${encodeURIComponent(sessionId)}/validation`);
  },

  preview(sessionId: string, dataset: DatasetType, limit = 10): Promise<PreviewPayload> {
    return request(
      `/api/sessions/${encodeURIComponent(sessionId)}/preview/${dataset}?limit=${limit}`,
    );
  },

  getInsights(sessionId: string): Promise<InsightsPayload> {
    return request(`/api/sessions/${encodeURIComponent(sessionId)}/insights`);
  },

  deleteSession(sessionId: string): Promise<{ deleted: boolean }> {
    return request(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
  },

  configure(sessionId: string, config: ForecastConfig): Promise<ConfigureResponse> {
    return request("/api/forecast/configure", jsonInit({ session_id: sessionId, config }));
  },

  startTraining(sessionId: string, config: ForecastConfig): Promise<JobPayload> {
    return request("/api/forecast/train", jsonInit({ session_id: sessionId, config }));
  },

  getJob(jobId: string): Promise<JobPayload> {
    return request(`/api/forecast/jobs/${encodeURIComponent(jobId)}`);
  },

  getResults(jobId: string): Promise<ForecastResult> {
    return request(`/api/forecast/results/${encodeURIComponent(jobId)}`);
  },

  exportUrl(jobId: string, kind: string): string {
    return `${BASE_URL}/api/forecast/export/${encodeURIComponent(jobId)}/${kind}`;
  },
};
