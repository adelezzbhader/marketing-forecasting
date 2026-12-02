import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
import {
  DEFAULT_CONFIG,
  type ConfigureResponse,
  type ForecastConfig,
  type ForecastResult,
  type JobPayload,
  type SessionPayload,
} from "./types";

const SESSION_KEY = "mf.sessionId";
const JOB_KEY = "mf.jobId";
const CONFIG_KEY = "mf.config";

interface AppStateValue {
  session: SessionPayload | null;
  configure: ConfigureResponse | null;
  config: ForecastConfig;
  job: JobPayload | null;
  result: ForecastResult | null;
  loadingSession: boolean;
  serverOnline: boolean | null;
  error: string | null;
  setError: (message: string | null) => void;
  checkServer: () => Promise<boolean>;
  setSession: (session: SessionPayload | null) => void;
  setConfigure: (configure: ConfigureResponse | null) => void;
  setConfig: (config: ForecastConfig) => void;
  setJob: (job: JobPayload | null) => void;
  setResult: (result: ForecastResult | null) => void;
  refreshSession: () => Promise<void>;
  loadSession: (sessionId: string) => Promise<SessionPayload>;
  startTraining: (config: ForecastConfig) => Promise<JobPayload>;
  reset: () => void;
}

const AppStateContext = createContext<AppStateValue | null>(null);

function readConfig(): ForecastConfig {
  try {
    const raw = localStorage.getItem(CONFIG_KEY);
    if (!raw) return DEFAULT_CONFIG;
    const parsed = JSON.parse(raw) as Partial<ForecastConfig> | null;
    if (!parsed || typeof parsed !== "object") return DEFAULT_CONFIG;

    // Settings are persisted across releases. Only accept a fully valid shape so
    // an old/incomplete cached config can never make the configure request fail.
    const target = parsed.target;
    const frequency = parsed.frequency;
    const horizon = Number(parsed.horizon);

    if (target !== "revenue" && target !== "transactions" && target !== "quantity") {
      return DEFAULT_CONFIG;
    }
    if (frequency !== "D" && frequency !== "W" && frequency !== "M") {
      return DEFAULT_CONFIG;
    }
    if (!Number.isFinite(horizon) || horizon < 1 || horizon > 365) {
      return DEFAULT_CONFIG;
    }

    const filters =
      parsed.filters && typeof parsed.filters === "object" && !Array.isArray(parsed.filters)
        ? parsed.filters
        : {};

    return {
      target,
      frequency,
      horizon: Math.round(horizon),
      // The app always tests every available model and keeps the best one.
      // This also migrates configs cached by older releases.
      models: ["auto"],
      refund_treatment: parsed.refund_treatment === "include" ? "include" : "exclude",
      missing_policy:
        parsed.missing_policy === "zero" ||
        parsed.missing_policy === "interpolate" ||
        parsed.missing_policy === "drop"
          ? parsed.missing_policy
          : "auto",
      filters,
      use_auto_selection: true,
    };
  } catch {
    return DEFAULT_CONFIG;
  }
}

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [session, setSessionState] = useState<SessionPayload | null>(null);
  const [configure, setConfigure] = useState<ConfigureResponse | null>(null);
  const [config, setConfigState] = useState<ForecastConfig>(readConfig);
  const [job, setJob] = useState<JobPayload | null>(null);
  const [result, setResult] = useState<ForecastResult | null>(null);
  const [loadingSession, setLoadingSession] = useState(true);
  const [serverOnline, setServerOnline] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

  const sessionRef = useRef<string | null>(null);

  const clearRunState = useCallback(() => {
    setJob(null);
    setResult(null);
    setConfigure(null);
    localStorage.removeItem(JOB_KEY);
  }, []);

  const resetFilters = useCallback(() => {
    const next = { ...readConfig(), filters: {} };
    setConfigState(next);
    localStorage.setItem(CONFIG_KEY, JSON.stringify(next));
  }, []);

  const setSession = useCallback(
    (next: SessionPayload | null) => {
      const previousId = sessionRef.current;
      const nextId = next?.session_id ?? null;
      if (nextId !== previousId) {
        // A different dataset means previous filters/job/results no longer apply.
        clearRunState();
        resetFilters();
        sessionRef.current = nextId;
      }
      setSessionState(next);
      if (next) {
        localStorage.setItem(SESSION_KEY, next.session_id);
      } else {
        localStorage.removeItem(SESSION_KEY);
      }
    },
    [clearRunState, resetFilters],
  );

  const setConfig = useCallback((next: ForecastConfig) => {
    setConfigState(next);
    localStorage.setItem(CONFIG_KEY, JSON.stringify(next));
  }, []);

  const checkServer = useCallback(async () => {
    try {
      const health = await api.health();
      const online = health.status === "ok";
      setServerOnline(online);
      return online;
    } catch {
      setServerOnline(false);
      return false;
    }
  }, []);

  // Restore the previous session (and its latest job) after a page refresh.
  useEffect(() => {
    let cancelled = false;
    const boot = async () => {
      try {
        const health = await api.health();
        if (!cancelled) setServerOnline(health.status === "ok");
      } catch {
        if (!cancelled) setServerOnline(false);
      }

      const sessionId = localStorage.getItem(SESSION_KEY);
      const jobId = localStorage.getItem(JOB_KEY);
      if (!sessionId) {
        if (!cancelled) setLoadingSession(false);
        return;
      }
      try {
        const restored = await api.getSession(sessionId);
        if (cancelled) return;
        sessionRef.current = restored.session_id;
        setSessionState(restored);
        if (jobId) {
          try {
            const restoredJob = await api.getJob(jobId);
            if (cancelled) return;
            setJob(restoredJob);
            if (restoredJob.status === "succeeded") {
              const restoredResult = await api.getResults(jobId);
              if (!cancelled) setResult(restoredResult);
            }
          } catch {
            localStorage.removeItem(JOB_KEY);
          }
        }
      } catch {
        localStorage.removeItem(SESSION_KEY);
        localStorage.removeItem(JOB_KEY);
      } finally {
        if (!cancelled) setLoadingSession(false);
      }
    };
    void boot();
    return () => {
      cancelled = true;
    };
  }, []);

  // Keep the server indicator honest. If the backend process dies (for example
  // after a Windows socket error), the UI shows it instead of failing silently.
  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const health = await api.health();
        if (!cancelled) setServerOnline(health.status === "ok");
      } catch {
        if (!cancelled) setServerOnline(false);
      }
    };
    const interval = window.setInterval(() => void check(), 15000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  const refreshSession = useCallback(async () => {
    if (!session) return;
    const fresh = await api.getSession(session.session_id);
    setSession(fresh);
  }, [session, setSession]);

  const loadSession = useCallback(
    async (sessionId: string) => {
      const loaded = await api.getSession(sessionId);
      setSession(loaded);
      return loaded;
    },
    [setSession],
  );

  const startTraining = useCallback(
    async (nextConfig: ForecastConfig) => {
      if (!session) throw new ApiError("Upload datasets before training a forecast.", 400);
      setError(null);
      setResult(null);
      const started = await api.startTraining(session.session_id, nextConfig);
      setJob(started);
      localStorage.setItem(JOB_KEY, started.job_id);
      setConfig(nextConfig);
      return started;
    },
    [session, setConfig],
  );

  // Poll any run that is still in flight, regardless of the current page, so a
  // completed forecast unlocks Results and Export everywhere in the app.
  useEffect(() => {
    if (!job || (job.status !== "queued" && job.status !== "running")) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const fresh = await api.getJob(job.job_id);
        if (cancelled) return;
        if (fresh.status === "succeeded") {
          // Load the result before flipping the job status: that state change
          // tears this effect down and would cancel the pending fetch.
          const loaded = await api.getResults(fresh.job_id);
          if (cancelled) return;
          setResult(loaded);
        }
        setJob(fresh);
      } catch {
        // The training page surfaces connection errors; keep the persisted job.
      }
    };
    void tick();
    const interval = window.setInterval(() => void tick(), 2000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [job?.job_id, job?.status]);

  const reset = useCallback(() => {
    const sessionId = session?.session_id ?? localStorage.getItem(SESSION_KEY);
    if (sessionId) {
      void api.deleteSession(sessionId).catch(() => undefined);
    }
    setSessionState(null);
    sessionRef.current = null;
    setJob(null);
    setResult(null);
    setConfigure(null);
    setConfigState(DEFAULT_CONFIG);
    localStorage.removeItem(SESSION_KEY);
    localStorage.removeItem(JOB_KEY);
    localStorage.removeItem(CONFIG_KEY);
  }, [session]);

  const value = useMemo<AppStateValue>(
    () => ({
      session,
      configure,
      config,
      job,
      result,
      loadingSession,
      serverOnline,
      error,
      setError,
      checkServer,
      setSession,
      setConfigure,
      setConfig,
      setJob,
      setResult,
      refreshSession,
      loadSession,
      startTraining,
      reset,
    }),
    [
      session,
      configure,
      config,
      job,
      result,
      loadingSession,
      serverOnline,
      error,
      checkServer,
      setSession,
      setConfig,
      refreshSession,
      loadSession,
      startTraining,
      reset,
    ],
  );

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

export function useApp(): AppStateValue {
  const context = useContext(AppStateContext);
  if (!context) throw new Error("useApp must be used inside AppStateProvider");
  return context;
}
