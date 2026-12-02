"""Tests for on-disk session persistence and legacy metadata migration."""

from __future__ import annotations

import json

import app.store as store_module
from app.store import SessionStore


def _make_store(tmp_path, monkeypatch) -> SessionStore:
    monkeypatch.setattr(store_module, "UPLOAD_DIR", tmp_path / "sessions")
    monkeypatch.setattr(store_module, "JOB_DIR", tmp_path / "jobs")
    return SessionStore()


def test_session_survives_a_process_restart(tmp_path, monkeypatch) -> None:
    store = _make_store(tmp_path, monkeypatch)
    session = store.create_session()
    store.add_raw_file(session, "transactions.csv", b"timestamp,gross_revenue\n2024-01-01,10\n")
    store.save_session(session)

    # Simulate a restart: drop the in-memory cache and load from meta.json.
    store.sessions.clear()
    restored = store.get_session(session.id)
    payload = restored.payload()

    assert isinstance(restored.files, dict)
    assert len(payload["files"]) == 1
    assert payload["files"][0]["filename"] == "transactions.csv"
    assert payload["mapping"]


def test_legacy_list_files_metadata_is_migrated(tmp_path, monkeypatch) -> None:
    store = _make_store(tmp_path, monkeypatch)
    session = store.create_session()
    store.add_raw_file(session, "transactions.csv", b"timestamp,gross_revenue\n2024-01-01,10\n")
    store.save_session(session)

    meta_path = session.directory / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    # Older builds wrote the API-shaped list into meta.json.
    meta["files"] = [{"file_id": file_id, **file} for file_id, file in meta["files"].items()]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    store.sessions.clear()
    restored = store.get_session(session.id)

    assert isinstance(restored.files, dict)
    assert restored.files[list(restored.files)[0]]["filename"] == "transactions.csv"
    assert restored.payload()["files"][0]["file_id"] in restored.files

    # The migration is persisted, so the next restart reads the current format.
    saved = json.loads(meta_path.read_text(encoding="utf-8"))
    assert isinstance(saved["files"], dict)


def test_orphaned_running_job_is_marked_interrupted(tmp_path, monkeypatch) -> None:
    store = _make_store(tmp_path, monkeypatch)
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    job_id = "job_interrupted"
    (jobs_dir / f"{job_id}.json").write_text(
        json.dumps(
            {
                "job_id": job_id,
                "session_id": "ses_test",
                "status": "running",
                "stage": "Training models",
                "progress": 42,
                "message": "Training ARIMA / SARIMA",
                "logs": [],
                "config": {},
            }
        ),
        encoding="utf-8",
    )

    job = store.get_job(job_id)

    assert job.status == "failed"
    assert job.stage == "Interrupted"
    assert "restarted" in (job.error or "")
    saved = json.loads((jobs_dir / f"{job_id}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
