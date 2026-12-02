"""In-memory + on-disk session and job storage.

Raw uploaded files are preserved untouched under ``storage/sessions/<id>/raw``.
Cleaned working copies are stored separately as pickles. Nothing in the raw folder
is ever modified.
"""

from __future__ import annotations

import json
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from .config import (
    JOB_DIR,
    MAX_FILES_PER_UPLOAD,
    SESSION_TTL_HOURS,
    UPLOAD_DIR,
)
from .datasets import (
    DATASET_ORDER,
    DATASET_SPECS,
    clean_dataset,
    detect_dataset,
    read_table,
    validate_session,
)
from .utils import new_id, to_jsonable, utcnow


def _ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    JOB_DIR.mkdir(parents=True, exist_ok=True)


def _normalize_files(raw: Any) -> dict[str, dict[str, Any]]:
    """Accept both the current dict format and older list-based metadata.

    Earlier builds persisted ``session.payload()["files"]`` (a list) into
    meta.json. Loading that back as a dict broke every request that touched the
    session, so older sessions are migrated here instead of failing with 500.
    """
    if isinstance(raw, dict):
        return {str(file_id): meta for file_id, meta in raw.items() if isinstance(meta, dict)}
    if isinstance(raw, list):
        files: dict[str, dict[str, Any]] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            file_id = item.get("file_id")
            if not file_id:
                continue
            files[str(file_id)] = {key: value for key, value in item.items() if key != "file_id"}
        return files
    return {}


def _normalize_mapping(raw: Any) -> dict[str, str | None]:
    if not isinstance(raw, dict):
        return {}
    return {
        str(file_id): (str(dataset_type) if dataset_type is not None else None)
        for file_id, dataset_type in raw.items()
    }


@dataclass
class Session:
    id: str
    directory: Path
    created_at: str = field(default_factory=utcnow)
    updated_at: str = field(default_factory=utcnow)
    demo: bool = False
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    assignments: dict[str, str | None] = field(default_factory=dict)
    reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_dir(self) -> Path:
        return self.directory / "raw"

    @property
    def clean_dir(self) -> Path:
        return self.directory / "clean"

    def cleaned_path(self, dataset_type: str) -> Path:
        return self.clean_dir / f"{dataset_type}.pkl"

    def dataset_type_for_file(self, file_id: str) -> str | None:
        return self.assignments.get(file_id)

    def files_for_type(self, dataset_type: str) -> list[str]:
        return [fid for fid, dtype in self.assignments.items() if dtype == dataset_type]

    def load_frames(self) -> dict[str, pd.DataFrame]:
        frames: dict[str, pd.DataFrame] = {}
        for dtype in DATASET_ORDER:
            path = self.cleaned_path(dtype)
            if path.exists() and self.files_for_type(dtype):
                try:
                    frames[dtype] = pd.read_pickle(path)
                except Exception:
                    continue
        return frames

    def load_frame(self, dataset_type: str) -> pd.DataFrame | None:
        path = self.cleaned_path(dataset_type)
        if not path.exists():
            return None
        try:
            return pd.read_pickle(path)
        except Exception:
            return None

    def payload(self) -> dict[str, Any]:
        files = []
        for file_id, meta in self.files.items():
            files.append({"file_id": file_id, **meta})
        return {
            "session_id": self.id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "demo": self.demo,
            "files": files,
            "mapping": {fid: dtype for fid, dtype in self.assignments.items()},
            "validation": self.validation,
        }


@dataclass
class Job:
    id: str
    session_id: str
    status: str = "queued"
    stage: str = "Queued"
    progress: int = 0
    message: str = "Waiting to start"
    logs: list[dict[str, Any]] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = field(default_factory=utcnow)
    updated_at: str = field(default_factory=utcnow)
    started_at: str | None = None
    finished_at: str | None = None
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    @property
    def path(self) -> Path:
        return JOB_DIR / f"{self.id}.json"

    def update(self, stage: str | None = None, progress: int | None = None, message: str | None = None) -> None:
        with self._lock:
            if stage is not None:
                self.stage = stage
            if progress is not None:
                self.progress = max(0, min(100, int(progress)))
            if message is not None:
                self.message = message
                self.logs.append({"timestamp": utcnow(), "stage": self.stage, "message": message})
                self.logs = self.logs[-200:]
            self.updated_at = utcnow()

    def payload(self, include_result: bool = True) -> dict[str, Any]:
        with self._lock:
            data = {
                "job_id": self.id,
                "session_id": self.session_id,
                "status": self.status,
                "stage": self.stage,
                "progress": self.progress,
                "message": self.message,
                "logs": list(self.logs),
                "config": self.config,
                "error": self.error,
                "created_at": self.created_at,
                "updated_at": self.updated_at,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
            }
            if include_result and self.result is not None:
                data["result"] = self.result
            return to_jsonable(data)

    def save(self) -> None:
        try:
            payload = self.payload(include_result=True)
            self.path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        except Exception:
            # Persistence is best-effort; the in-memory job remains usable.
            pass


class SessionStore:
    def __init__(self) -> None:
        _ensure_dirs()
        self.sessions: dict[str, Session] = {}
        self.jobs: dict[str, Job] = {}
        self._lock = threading.RLock()
        self.cleanup_expired()

    # ------------------------------------------------------------------ sessions
    def create_session(self, demo: bool = False) -> Session:
        session_id = new_id("ses_")
        directory = UPLOAD_DIR / session_id
        (directory / "raw").mkdir(parents=True, exist_ok=True)
        (directory / "clean").mkdir(parents=True, exist_ok=True)
        session = Session(id=session_id, directory=directory, demo=demo)
        with self._lock:
            self.sessions[session_id] = session
        self.save_session(session)
        return session

    def get_session(self, session_id: str) -> Session:
        with self._lock:
            session = self.sessions.get(session_id)
        if session is not None:
            return session
        directory = UPLOAD_DIR / session_id
        meta_path = directory / "meta.json"
        if not meta_path.exists():
            raise KeyError("Session not found or expired.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        session = Session(
            id=meta["session_id"],
            directory=directory,
            created_at=meta.get("created_at", utcnow()),
            updated_at=meta.get("updated_at", utcnow()),
            demo=bool(meta.get("demo")),
            files=_normalize_files(meta.get("files", {})),
            assignments=_normalize_mapping(meta.get("mapping", {})),
            reports=meta.get("reports", {}),
            validation=meta.get("validation", {}),
        )
        with self._lock:
            self.sessions[session_id] = session
        # Rewrite legacy metadata in the current format so it stays readable.
        self.save_session(session)
        return session

    def save_session(self, session: Session) -> None:
        session.updated_at = utcnow()
        meta = session.payload()
        # payload() exposes files as a list for the API. Storage needs the
        # keyed mapping so a reloaded session can rebuild the same structure.
        meta["files"] = session.files
        meta["mapping"] = session.assignments
        meta["reports"] = session.reports
        (session.directory / "meta.json").write_text(
            json.dumps(to_jsonable(meta), ensure_ascii=False, allow_nan=False),
            encoding="utf-8",
        )

    def add_raw_file(
        self,
        session: Session,
        filename: str,
        content: bytes,
        preferred_type: str | None = None,
    ) -> dict[str, Any]:
        if len(session.files) >= MAX_FILES_PER_UPLOAD:
            raise ValueError(f"A maximum of {MAX_FILES_PER_UPLOAD} files can be uploaded per session.")
        suffix = Path(filename).suffix.lower()
        file_id = new_id("file_")
        stored_name = f"{file_id}{suffix}"
        path = session.raw_dir / stored_name
        path.write_bytes(content)

        detection = {"detected_type": None, "confidence": 0.0, "confident": False, "alternatives": []}
        try:
            preview = read_table(path, nrows=100)
            detection = detect_dataset(filename, list(preview.columns))
        except Exception as exc:
            detection["error"] = str(exc)[:300]

        dataset_type = preferred_type or detection.get("detected_type")
        meta = {
            "filename": filename,
            "stored_name": stored_name,
            "size_bytes": len(content),
            "detected_type": detection.get("detected_type"),
            "confidence": detection.get("confidence", 0.0),
            "confident": detection.get("confident", False),
            "alternatives": detection.get("alternatives", []),
            "detection_error": detection.get("error"),
        }
        session.files[file_id] = meta
        if preferred_type is not None or dataset_type is not None:
            session.assignments[file_id] = dataset_type
        return {"file_id": file_id, "filename": filename, **meta}

    def add_raw_path(
        self,
        session: Session,
        filename: str,
        source: Path,
        preferred_type: str | None = None,
    ) -> dict[str, Any]:
        return self.add_raw_file(session, filename, source.read_bytes(), preferred_type=preferred_type)

    def rebuild(self, session: Session) -> None:
        """Clean every assigned dataset, validate cross-table relationships and persist."""
        reports: dict[str, dict[str, Any]] = {}
        frames: dict[str, pd.DataFrame] = {}
        failed: dict[str, str] = {}
        session.reports = {}

        for dtype in DATASET_ORDER:
            file_ids = session.files_for_type(dtype)
            if not file_ids:
                continue
            if len(file_ids) > 1:
                # Duplicate mappings are surfaced by validation; only the first is cleaned.
                pass
            file_id = file_ids[0]
            file_meta = session.files[file_id]
            raw_path = session.raw_dir / file_meta["stored_name"]
            try:
                raw = read_table(raw_path)
                cleaned, report = clean_dataset(raw, dtype)
                report["filename"] = file_meta["filename"]
                report["file_id"] = file_id
                report["detection"] = {
                    "detected_type": file_meta.get("detected_type"),
                    "confidence": file_meta.get("confidence"),
                    "confident": file_meta.get("confident"),
                }
                cleaned.to_pickle(session.cleaned_path(dtype))
                reports[dtype] = report
                frames[dtype] = cleaned
                file_meta["rows"] = report["rows"]
                file_meta["columns"] = report["columns"]
                file_meta["dataset_type"] = dtype
            except Exception as exc:
                failed[dtype] = str(exc)[:500]
                report = {
                    "dataset_type": dtype,
                    "label": DATASET_SPECS[dtype]["label"],
                    "filename": file_meta["filename"],
                    "file_id": file_id,
                    "rows": 0,
                    "columns": 0,
                    "column_names": [],
                    "missing_total": 0,
                    "missing_by_column": {},
                    "duplicate_rows": 0,
                    "duplicate_keys": 0,
                    "missing_key_values": 0,
                    "key_column": DATASET_SPECS[dtype]["key"],
                    "invalid_timestamps": 0,
                    "invalid_numeric_values": 0,
                    "dropped_rows": 0,
                    "date_range": None,
                    "quality_score": 0,
                    "issues": [
                        {
                            "severity": "error",
                            "code": "dataset_unreadable",
                            "dataset": dtype,
                            "message": f"The {DATASET_SPECS[dtype]['label']} dataset could not be read: {str(exc)[:250]}",
                            "recommendation": "Re-upload a valid CSV/XLSX file with the expected columns.",
                            "count": None,
                        }
                    ],
                }
                reports[dtype] = report
                cleaned_path = session.cleaned_path(dtype)
                if cleaned_path.exists():
                    cleaned_path.unlink()

        assignments = {fid: dtype for fid, dtype in session.assignments.items() if dtype}
        validation = validate_session(frames, reports, assignments)

        for dtype, error in failed.items():
            if dtype != "transactions":
                validation["issues"].append(
                    {
                        "severity": "warning",
                        "code": "optional_dataset_unusable",
                        "dataset": dtype,
                        "message": f"The optional {DATASET_SPECS[dtype]['label']} dataset could not be used: {error[:200]}",
                        "recommendation": "Core forecasting still works. Re-upload this file to enable related filters.",
                        "count": None,
                    }
                )
                validation["warnings_count"] = validation.get("warnings_count", 0) + 1

        # Preserve the total validation issue list sorted by severity.
        order = {"error": 0, "warning": 1, "info": 2}
        validation["issues"] = sorted(validation.get("issues", []), key=lambda item: order.get(item.get("severity"), 3))
        validation["errors_count"] = sum(1 for i in validation["issues"] if i.get("severity") == "error")
        validation["warnings_count"] = sum(1 for i in validation["issues"] if i.get("severity") == "warning")
        validation["info_count"] = sum(1 for i in validation["issues"] if i.get("severity") == "info")
        validation["ready"] = validation["errors_count"] == 0

        session.reports = reports
        session.validation = validation
        self.save_session(session)

    def update_mapping(self, session: Session, mapping: dict[str, str | None]) -> None:
        for file_id, dtype in mapping.items():
            if file_id not in session.files:
                continue
            if dtype in (None, "", "null", "none"):
                session.assignments.pop(file_id, None)
                continue
            if dtype not in DATASET_SPECS:
                raise ValueError(f"Unknown dataset type '{dtype}'.")
            session.assignments[file_id] = dtype
        self.rebuild(session)

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            session = self.sessions.pop(session_id, None)
        directory = session.directory if session else UPLOAD_DIR / session_id
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)

    def cleanup_expired(self) -> None:
        cutoff = time.time() - SESSION_TTL_HOURS * 3600
        for directory in list(UPLOAD_DIR.glob("ses_*")) + list(JOB_DIR.glob("job_*")):
            try:
                if directory.stat().st_mtime < cutoff:
                    if directory.is_dir():
                        shutil.rmtree(directory, ignore_errors=True)
                    else:
                        directory.unlink(missing_ok=True)
            except OSError:
                continue

    # ------------------------------------------------------------------ jobs
    def create_job(self, session_id: str, config: dict[str, Any]) -> Job:
        job = Job(id=new_id("job_"), session_id=session_id, config=to_jsonable(config))
        with self._lock:
            self.jobs[job.id] = job
        job.save()
        return job

    def get_job(self, job_id: str) -> Job:
        with self._lock:
            job = self.jobs.get(job_id)
        if job is not None:
            return job
        path = JOB_DIR / f"{job_id}.json"
        if not path.exists():
            raise KeyError("Job not found.")
        data = json.loads(path.read_text(encoding="utf-8"))
        job = Job(
            id=data["job_id"],
            session_id=data["session_id"],
            status=data.get("status", "failed"),
            stage=data.get("stage", ""),
            progress=data.get("progress", 0),
            message=data.get("message", ""),
            logs=data.get("logs", []),
            config=data.get("config", {}),
            result=data.get("result"),
            error=data.get("error"),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
        )
        if job.status in {"queued", "running"}:
            # A job that is only on disk cannot still be running: the thread
            # that owned it died with the previous server process. Mark it as
            # interrupted instead of letting the UI poll forever.
            job.status = "failed"
            job.stage = "Interrupted"
            job.progress = 100
            job.message = "Training was interrupted because the server restarted."
            job.error = (
                "The server restarted while this job was running, so training did not finish. "
                "Return to configuration and start training again."
            )
            job.finished_at = utcnow()
            job.save()
        with self._lock:
            self.jobs[job_id] = job
        return job

    def find_result_job(self, job_id: str) -> Job:
        return self.get_job(job_id)


store = SessionStore()
