"""FastAPI application and HTTP API.

Real endpoints used by the frontend:
- POST   /api/upload
- POST   /api/demo
- GET    /api/sessions/{session_id}
- POST   /api/sessions/{session_id}/mapping
- DELETE /api/sessions/{session_id}
- GET    /api/sessions/{session_id}/preview/{dataset_type}
- GET    /api/sessions/{session_id}/insights
- POST   /api/forecast/configure
- POST   /api/forecast/train
- GET    /api/forecast/jobs/{job_id}
- GET    /api/forecast/results/{job_id}
- GET    /api/forecast/export/{job_id}/{kind}
"""

from __future__ import annotations

import io
import json
import logging
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .config import (
    ALLOWED_EXTENSIONS,
    BUNDLED_FILES,
    CORS_ORIGINS,
    FRONTEND_DIST,
    MAX_FILE_SIZE_BYTES,
    MAX_FILE_SIZE_MB,
    MAX_FILES_PER_UPLOAD,
)
from .exports import EXPORT_KINDS, build_export
from .insights import build_insights
from .pipeline import build_configure_response, build_training_result, normalize_config
from .schemas import ForecastRequest, MappingUpdate
from .store import Job, Session, store
from .utils import to_jsonable

logger = logging.getLogger("marketing_forecast")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(
    title="Marketing Forecasting API",
    version=__version__,
    description="Real revenue/time-series forecasting with validation, evaluation and exports.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ValueError)
async def value_error_handler(_, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(KeyError)
async def key_error_handler(_, exc: KeyError):
    message = exc.args[0] if exc.args else "Resource not found."
    return JSONResponse(status_code=404, content={"detail": str(message)})


@app.exception_handler(Exception)
async def unhandled_handler(_, exc: Exception):
    logger.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": f"Unexpected server error: {exc}"})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _session_or_404(session_id: str) -> Session:
    try:
        return store.get_session(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Session not found or expired. Upload the datasets again.")


async def _read_upload(upload: UploadFile) -> bytes:
    filename = upload.filename or "upload.csv"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"'{filename}' has an unsupported file type. Upload CSV or XLSX files.",
        )
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"'{filename}' exceeds the {MAX_FILE_SIZE_MB} MB file size limit.",
            )
        chunks.append(chunk)
    if total == 0:
        raise HTTPException(status_code=400, detail=f"'{filename}' is empty.")
    return b"".join(chunks)


def _job_runner(job: Job, session: Session, config: dict[str, Any]) -> None:
    job.status = "running"
    job.started_at = job.updated_at
    job.update("Starting", 1, "Preparing the forecasting pipeline")
    job.save()

    def progress(stage: str, pct: int, message: str) -> None:
        job.update(stage, pct, message)
        job.save()

    try:
        result = build_training_result(session, config, progress=progress)
        job.result = result
        job.status = "succeeded"
        job.finished_at = job.updated_at
        job.update("Complete", 100, "Forecast and evaluation completed successfully")
    except ValueError as exc:
        job.status = "failed"
        job.error = str(exc)
        job.finished_at = job.updated_at
        job.update("Failed", 100, f"Training failed: {exc}")
        logger.warning("Training failed for job %s: %s", job.id, exc)
    except Exception as exc:  # pragma: no cover - defensive
        job.status = "failed"
        job.error = f"Unexpected training error: {exc}"
        job.finished_at = job.updated_at
        job.update("Failed", 100, job.error)
        logger.exception("Training crashed for job %s", job.id)
    finally:
        job.save()


# ---------------------------------------------------------------------------
# System
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": __version__,
        "max_file_size_mb": MAX_FILE_SIZE_MB,
        "frontend_built": FRONTEND_DIST.exists(),
    }


# ---------------------------------------------------------------------------
# Sessions / upload / validation
# ---------------------------------------------------------------------------


@app.post("/api/upload")
async def upload(
    files: list[UploadFile] = File(...),
    mapping: str | None = Form(default=None),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="Select at least one file to upload.")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status_code=400, detail=f"A maximum of {MAX_FILES_PER_UPLOAD} files can be uploaded per session.")

    session = store.create_session()
    try:
        for upload_file in files:
            content = await _read_upload(upload_file)
            store.add_raw_file(session, upload_file.filename or "upload.csv", content)

        if mapping:
            try:
                mapping_data = json.loads(mapping)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="The mapping field must be valid JSON.")
            if isinstance(mapping_data, dict):
                # Mapping may be keyed by filename or by file_id.
                by_name = {meta["filename"]: fid for fid, meta in session.files.items()}
                for key, dtype in mapping_data.items():
                    fid = key if key in session.files else by_name.get(key)
                    if fid and isinstance(dtype, str) and dtype:
                        if dtype not in {"transactions", "events", "campaigns", "products", "customers"}:
                            raise HTTPException(status_code=400, detail=f"Unknown dataset type '{dtype}'.")
                        session.assignments[fid] = dtype

        store.rebuild(session)
        return {**session.payload(), "upload_warnings": _upload_warnings(session)}
    except HTTPException:
        store.delete_session(session.id)
        raise
    except Exception:
        store.delete_session(session.id)
        raise


@app.post("/api/demo")
def load_demo() -> dict[str, Any]:
    missing = [name for name in BUNDLED_FILES.values() if not (Path(__file__).resolve().parents[2] / name).exists()]
    if missing:
        from .config import BUNDLED_DATA_DIR

        missing = [name for name in BUNDLED_FILES.values() if not (BUNDLED_DATA_DIR / name).exists()]
    if missing:
        raise HTTPException(
            status_code=404,
            detail="Bundled datasets are not available: " + ", ".join(missing),
        )
    from .config import BUNDLED_DATA_DIR

    session = store.create_session(demo=True)
    try:
        for dtype, filename in BUNDLED_FILES.items():
            source = BUNDLED_DATA_DIR / filename
            store.add_raw_path(session, filename, source, preferred_type=dtype)
        store.rebuild(session)
        return {**session.payload(), "upload_warnings": _upload_warnings(session)}
    except Exception:
        store.delete_session(session.id)
        raise


def _upload_warnings(session: Session) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for file_id, meta in session.files.items():
        if not meta.get("dataset_type"):
            warnings.append(
                {
                    "severity": "warning",
                    "code": "unmapped_file",
                    "message": f"'{meta.get('filename')}' was uploaded but could not be mapped to a dataset.",
                    "recommendation": "Correct the dataset mapping to include this file.",
                }
            )
        elif not meta.get("confident"):
            warnings.append(
                {
                    "severity": "info",
                    "code": "low_detection_confidence",
                    "message": f"'{meta.get('filename')}' was matched to {meta.get('dataset_type')} with lower confidence.",
                    "recommendation": "Verify the dataset mapping before continuing.",
                }
            )
    return warnings


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    session = _session_or_404(session_id)
    return session.payload()


@app.post("/api/sessions/{session_id}/mapping")
def update_mapping(session_id: str, payload: MappingUpdate) -> dict[str, Any]:
    session = _session_or_404(session_id)
    store.update_mapping(session, payload.mapping)
    return session.payload()


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str) -> dict[str, Any]:
    _session_or_404(session_id)
    store.delete_session(session_id)
    return {"deleted": True, "session_id": session_id}


@app.get("/api/sessions/{session_id}/validation")
def get_validation(session_id: str) -> dict[str, Any]:
    session = _session_or_404(session_id)
    return to_jsonable(session.validation)


@app.post("/api/validate")
def validate(payload: dict[str, Any]) -> dict[str, Any]:
    session_id = payload.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required.")
    session = _session_or_404(str(session_id))
    return to_jsonable(session.validation)


@app.get("/api/sessions/{session_id}/preview/{dataset_type}")
def preview(session_id: str, dataset_type: str, limit: int = Query(default=10, ge=1, le=100)) -> dict[str, Any]:
    session = _session_or_404(session_id)
    if dataset_type not in {"transactions", "events", "campaigns", "products", "customers"}:
        raise HTTPException(status_code=400, detail="Unknown dataset type.")
    frame = session.load_frame(dataset_type)
    if frame is None:
        raise HTTPException(status_code=404, detail=f"No usable {dataset_type} dataset in this session.")
    head = frame.head(limit).copy()
    return {
        "dataset_type": dataset_type,
        "total_rows": int(len(frame)),
        "columns": [str(c) for c in frame.columns],
        "rows": to_jsonable(head.to_dict(orient="records")),
        "note": "Preview of the uploaded working copy. Forecast exports never include customer-level records.",
    }


@app.get("/api/sessions/{session_id}/insights")
def insights(session_id: str) -> dict[str, Any]:
    session = _session_or_404(session_id)
    _ensure_ready(session)
    return build_insights(session)


# ---------------------------------------------------------------------------
# Forecast
# ---------------------------------------------------------------------------


def _ensure_ready(session: Session) -> None:
    if not session.validation or not session.validation.get("ready"):
        issues = (session.validation or {}).get("issues", [])
        errors = [issue for issue in issues if issue.get("severity") == "error"]
        detail = errors[0]["message"] if errors else "The uploaded data is not ready for forecasting."
        raise HTTPException(status_code=400, detail=detail)


@app.post("/api/forecast/configure")
def configure(payload: ForecastRequest) -> dict[str, Any]:
    session = _session_or_404(payload.session_id)
    _ensure_ready(session)
    return build_configure_response(session, payload.config)


@app.post("/api/forecast/train")
def train(payload: ForecastRequest) -> dict[str, Any]:
    session = _session_or_404(payload.session_id)
    _ensure_ready(session)
    config = normalize_config(payload.config)
    job = store.create_job(session.id, config)
    thread = threading.Thread(target=_job_runner, args=(job, session, config), daemon=True)
    thread.start()
    return job.payload(include_result=False)


@app.get("/api/forecast/jobs/{job_id}")
def get_job(job_id: str, include_result: bool = Query(default=False)) -> dict[str, Any]:
    try:
        job = store.get_job(job_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.payload(include_result=include_result)


@app.get("/api/forecast/results/{job_id}")
def get_results(job_id: str) -> dict[str, Any]:
    try:
        job = store.get_job(job_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status == "failed":
        raise HTTPException(status_code=400, detail=job.error or "Training failed.")
    if job.status != "succeeded" or job.result is None:
        raise HTTPException(status_code=409, detail=f"Training is not complete yet (status: {job.status}).")
    return to_jsonable(job.result)


@app.get("/api/forecast/export/{job_id}/{kind}")
def export(job_id: str, kind: str) -> Response:
    if kind not in EXPORT_KINDS:
        raise HTTPException(
            status_code=400,
            detail="Unknown export type. Use " + ", ".join(EXPORT_KINDS) + ".",
        )
    try:
        job = store.get_job(job_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != "succeeded" or job.result is None:
        raise HTTPException(status_code=409, detail="Results are not ready for export.")
    data, filename, media_type = build_export(job.result, kind)
    headers = {"Content-Disposition": f'attachment; filename="{job_id[:12]}_{filename}"'}
    return Response(content=data, media_type=media_type, headers=headers)


@app.get("/api/forecast/jobs")
def list_jobs(session_id: str | None = Query(default=None), limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    jobs = list(store.jobs.values())
    if session_id:
        jobs = [j for j in jobs if j.session_id == session_id]
    jobs = sorted(jobs, key=lambda j: j.created_at, reverse=True)[:limit]
    return {"jobs": [j.payload(include_result=False) for j in jobs]}


# ---------------------------------------------------------------------------
# Frontend (production build)
# ---------------------------------------------------------------------------


class SPAStaticFiles(StaticFiles):
    """Serve the built React app, falling back to index.html for client routes.

    A plain StaticFiles mount returns 404 for /configure, /results and /export.
    Those URLs only exist inside the React router, so a browser refresh or a
    shared link would otherwise show a raw Not Found response.
    """

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            is_api = path == "api" or path.startswith("api/")
            has_extension = bool(Path(path).suffix)
            if exc.status_code == 404 and not is_api and not has_extension:
                return await super().get_response("index.html", scope)
            raise


if FRONTEND_DIST.exists():
    app.mount("/", SPAStaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
else:

    @app.get("/")
    def root() -> dict[str, Any]:
        return {
            "message": "Marketing Forecasting API is running.",
            "docs": "/docs",
            "note": "Build the frontend (cd frontend && npm install && npm run build) to serve the UI from this server.",
        }
