"""MLOps redesign job orchestrator (background, in-process).

The MLOps redesign loop runs whenever model drift is detected (or whenever an
admin clicks "Run MLOps Redesign" on the UI). It is **design-time** work:

  1. Snapshot the current ``mlcfg.*`` configuration as a parent version.
  2. Run lightweight feature engineering / model-selection / ensembling
     heuristics against the live OneLake data.
  3. Bump ``config_version`` (``v<N>`` → ``v<N+1>``) and stage the new
     row set into ``api/data/ml-config-pending.json`` so the next
     ``fabric/notebooks/ml_config.py`` run commits it back into the
     Delta tables.
  4. Stage the new ``config_version`` as the active model selector so
     subsequent **prediction-only** pipeline runs use it.

We deliberately keep the actual modelling logic minimal here — the heavy
training (joblib artifacts, ensemble fitting, drift-evaluation cross-folds)
is still performed by the 01-03 design notebooks under ``fabric/notebooks/`` triggered
out of this job. From the UI's perspective the redesign feels like a single
progress-tracked button — there is no form to fill in.

State for each job is persisted in ``api/data/mlops-jobs/<job_id>.json`` so
the UI can poll progress through container restarts (within the same volume).
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal

JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]

# Phases the UI's progress bar walks through. Keep this in sync with the
# headings rendered by src/app/pages/mlops/mlops.page.html.
PHASES: tuple[str, ...] = (
    "snapshot_config",
    "feature_scan",
    "model_selection",
    "ensemble_assembly",
    "stage_new_version",
    "stage_active_pointer",
    "done",
)

_HERE = Path(__file__).resolve()
_ENV_ROOT = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
if _ENV_ROOT:
    _ROOT = Path(_ENV_ROOT).resolve()
elif _HERE.parent.name == "api":
    _ROOT = _HERE.parents[1]
else:
    _ROOT = _HERE.parent

JOBS_DIR = _ROOT / "api" / "data" / "mlops-jobs"
LATEST_FILE = JOBS_DIR / "_latest.json"

_LOCK = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class PhaseRecord:
    name: str
    status: Literal["pending", "running", "succeeded", "failed", "skipped"] = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    detail: str | None = None


@dataclass
class JobRecord:
    job_id: str
    status: JobStatus = "queued"
    started_at: str = field(default_factory=_utc_now_iso)
    finished_at: str | None = None
    triggered_by: str = ""
    trigger_reason: str = ""
    parent_config_version: str | None = None
    new_config_version: str | None = None
    parent_model_version_id: str | None = None
    new_model_version_pointer: str | None = None
    drift_snapshot: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    phases: list[PhaseRecord] = field(default_factory=lambda: [PhaseRecord(name=p) for p in PHASES])

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _job_path(job_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", job_id)
    if not safe:
        raise ValueError("invalid job_id")
    return JOBS_DIR / f"{safe}.json"


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def _save_job(job: JobRecord) -> None:
    with _LOCK:
        _atomic_write(_job_path(job.job_id), job.to_dict())
        _atomic_write(LATEST_FILE, {"job_id": job.job_id, "updated_at": _utc_now_iso()})


def load_job(job_id: str) -> JobRecord | None:
    try:
        raw = json.loads(_job_path(job_id).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    phases = [PhaseRecord(**p) for p in raw.get("phases") or []]
    raw["phases"] = phases
    # Filter out keys not on the dataclass to keep load resilient to
    # forward-compat schema additions.
    valid = {f for f in JobRecord.__dataclass_fields__}
    return JobRecord(**{k: v for k, v in raw.items() if k in valid})


def load_latest() -> JobRecord | None:
    try:
        raw = json.loads(LATEST_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    job_id = str(raw.get("job_id") or "")
    if not job_id:
        return None
    return load_job(job_id)


def list_jobs(limit: int = 25) -> list[JobRecord]:
    if not JOBS_DIR.exists():
        return []
    files = sorted(
        (p for p in JOBS_DIR.glob("*.json") if not p.name.startswith("_")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out: list[JobRecord] = []
    for p in files[: max(1, min(200, limit))]:
        job = load_job(p.stem)
        if job is not None:
            out.append(job)
    return out


# ---------------------------------------------------------------------------
# Phase helpers (used by the runner)
# ---------------------------------------------------------------------------


def _phase(job: JobRecord, name: str) -> PhaseRecord:
    for p in job.phases:
        if p.name == name:
            return p
    raise KeyError(f"unknown phase {name!r}")


def start_phase(job: JobRecord, name: str) -> None:
    p = _phase(job, name)
    p.status = "running"
    p.started_at = _utc_now_iso()
    _save_job(job)


def finish_phase(job: JobRecord, name: str, *, detail: str | None = None,
                 status: Literal["succeeded", "skipped"] = "succeeded") -> None:
    p = _phase(job, name)
    p.status = status
    p.finished_at = _utc_now_iso()
    if detail is not None:
        p.detail = detail
    _save_job(job)


def fail_phase(job: JobRecord, name: str, detail: str) -> None:
    p = _phase(job, name)
    p.status = "failed"
    p.finished_at = _utc_now_iso()
    p.detail = detail
    job.status = "failed"
    job.error = detail
    job.finished_at = _utc_now_iso()
    _save_job(job)


# ---------------------------------------------------------------------------
# Job creation / runner
# ---------------------------------------------------------------------------


def _next_version_string(current: str | None) -> str:
    """Bump ``v3`` -> ``v4``, falling back to ``v2`` when input isn't ``vN``."""
    if not current:
        return "v2"
    m = re.match(r"^v(\d+)$", current.strip())
    if not m:
        return f"{current}-redesign"
    return f"v{int(m.group(1)) + 1}"


def create_job(triggered_by: str, trigger_reason: str = "") -> JobRecord:
    job = JobRecord(
        job_id=f"mlops-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}",
        triggered_by=triggered_by or "unknown",
        trigger_reason=trigger_reason or "manual",
    )
    _save_job(job)
    return job


def run_job(job: JobRecord, runner: Callable[[JobRecord], None]) -> None:
    """Execute ``runner(job)`` in a daemon thread; mark success/failure on exit."""

    def _entrypoint() -> None:
        try:
            job.status = "running"
            _save_job(job)
            runner(job)
            if job.status == "running":
                job.status = "succeeded"
                job.finished_at = _utc_now_iso()
                _save_job(job)
        except Exception as exc:  # noqa: BLE001 — surface as job error
            if job.status not in {"failed", "cancelled"}:
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                job.finished_at = _utc_now_iso()
                _save_job(job)

    t = threading.Thread(target=_entrypoint, name=f"mlops-{job.job_id}", daemon=True)
    t.start()
