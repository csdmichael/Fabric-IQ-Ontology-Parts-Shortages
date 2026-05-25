"""ML **design** pipeline — drift-triggered training & ensemble assembly.

Companion to ``ml_prediction_pipeline.py``. This module is the *training*
half of the MLOps split:

  Design  pipeline (THIS FILE) → runs when the API's ``/mlops/redesign`` job
                                  stages a new ``config_version`` (or on
                                  manual schedule). Trains ensemble members,
                                  uploads joblib artifacts, records a new
                                  ``model_version_id`` in
                                  ``mlout.ml_model_registry`` with
                                  ``status='active'``, and demotes the prior
                                  active version to ``status='archived'``.

  Prediction pipeline → runs on a frequent schedule (e.g. hourly). Loads the
                        latest ``status='active'`` ``model_version_id`` from
                        the registry, pulls the joblib artifacts, and only
                        writes ``pred_*`` tables. NO training, no fitting.

Why split:
    Training is expensive (~minutes) and only needs to happen when drift
    is detected. Prediction is cheap (~seconds) and should run on cadence
    so business users always see fresh shortage scores.

Everything heavy (``train_task``, ``build_prediction_frames``,
``write_predictions_to_onelake``, ``_load_deployment_target``) is reused
from ``ml_pipeline`` so the two halves stay in lockstep on feature schema.

CLI:
    python fabric/notebooks/ml_design_pipeline.py
    python fabric/notebooks/ml_design_pipeline.py --config-version v2
    python fabric/notebooks/ml_design_pipeline.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Reuse the heavy lifting from ml_pipeline so both halves stay in sync.
from ml_pipeline import (
    PipelineConfig,
    _REPO_ROOT,
    build_feature_frame,
    load_training_data,
    train_task,
)
from ml_config import (
    Ensemble,
    load_ml_config,
    new_version_id,
    record_efficiency,
    record_model_registry,
    record_performance,
    record_training_outputs,
    refresh_sql_endpoint_metadata,
    write_artifacts_to_onelake_files,
)
from onelake_sql import OneLakeUnavailable, get_client, _load_deployment_target


def _previous_active_version(client) -> str | None:
    try:
        rows = client.query(
            "SELECT TOP 1 model_version_id FROM dbo.ml_model_registry "
            "WHERE status = 'active' ORDER BY trained_at DESC",
            ttl=0,
        )
        if rows:
            return str(rows[0]["model_version_id"])
    except Exception:
        return None
    return None


def run_design(config: PipelineConfig) -> dict[str, Any]:
    """Train + register a new model_version_id. Does NOT write pred_* tables."""
    started = time.time()
    client = get_client()
    deployment = _load_deployment_target()

    print(f"[design] loading customer config_version={config.config_version!r}...", flush=True)
    ml_config = load_ml_config(client, config_version=config.config_version)
    parent_version = _previous_active_version(client)

    print("[design] loading training data...", flush=True)
    raw = load_training_data(client)
    print("[design] building feature frame...", flush=True)
    features = build_feature_frame(raw, ml_config)
    print(f"[design]   feature frame: {features.shape}", flush=True)

    ensembles: dict[str, Ensemble] = {}
    for task in ("risk_classifier", "action_recommender", "demand_forecast"):
        n_members = len(ml_config.active_models(task))
        print(f"[design] training {task} ensemble ({n_members} active member(s))...", flush=True)
        ensembles[task] = train_task(task, features, ml_config, config)
        for m in ensembles[task].members:
            print(f"[design]   {task}/{m.model_id} ({m.algorithm}) metrics={m.metrics}", flush=True)

    version_id = new_version_id()
    print(f"[design] model_version_id={version_id}", flush=True)

    artifact_log: dict[str, str] = {}
    training_log: list[str] = []
    efficiency_log = ""
    performance_log = ""
    reg_msg = ""

    if config.write_to_onelake:
        print("[design] uploading joblib artifacts...", flush=True)
        artifact_uris = write_artifacts_to_onelake_files(
            deployment, version_id, ensembles,
            local_mirror_dir=_REPO_ROOT / "fabric" / "output" / "model_artifacts" / version_id,
        )
        for (task, model_id), uri in artifact_uris.items():
            artifact_log[f"{task}/{model_id}"] = uri

        print("[design] registering model in ml_model_registry (active)...", flush=True)
        reg_msg = record_model_registry(
            deployment, version_id, config.config_version, ensembles, artifact_uris,
            parent_version_id=parent_version, trained_rows=int(features.shape[0]),
        )
        print(f"[design]   {reg_msg}", flush=True)

        print("[design] writing training outputs (feature_importance / coefficients / metrics)...", flush=True)
        training_log = record_training_outputs(deployment, version_id, ensembles, ml_config)
        for msg in training_log:
            print(f"[design]   {msg}", flush=True)

        # Synthesise per-call latency estimate from training (no inference yet).
        timings_ms = {task: [0.0] for task in ensembles}
        print("[design] writing inference efficiency baseline...", flush=True)
        efficiency_log = record_efficiency(
            deployment, version_id, ensembles,
            latencies_ms=timings_ms,
            prediction_counts={t: int(features.shape[0]) for t in ensembles},
        )

        print("[design] writing aggregate performance...", flush=True)
        performance_log = record_performance(
            deployment, version_id, ensembles,
            sample_sizes={t: int(features.shape[0]) for t in ensembles},
        )

        refresh_msg = refresh_sql_endpoint_metadata(deployment)
        print(f"[design] {refresh_msg}", flush=True)
    else:
        print("[design] --dry-run: skipping OneLake writes", flush=True)

    elapsed = time.time() - started
    report = {
        "phase":                "design",
        "model_version_id":     version_id,
        "config_version":       config.config_version,
        "parent_version_id":    parent_version,
        "trained_at":           datetime.now(UTC).isoformat(timespec="seconds"),
        "elapsed_seconds":      round(elapsed, 2),
        "feature_rows":         int(features.shape[0]),
        "ensembles": {
            task: [
                {"model_id": m.model_id, "algorithm": m.algorithm,
                 "weight": m.weight, "metrics": m.metrics}
                for m in ens.members
            ]
            for task, ens in ensembles.items()
        },
        "artifact_uris":         artifact_log,
        "registry":              reg_msg,
        "training_outputs":      training_log,
        "efficiency":            efficiency_log,
        "performance":           performance_log,
    }
    report_dir = _REPO_ROOT / "fabric" / "output" / "ml_design"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"design_report_{version_id}.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[design] done in {elapsed:.1f}s. Report: {report_path}", flush=True)
    return report


def _parse_args(argv: list[str]) -> PipelineConfig:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Train only, skip OneLake writes (artifacts, registry).")
    parser.add_argument("--config-version", type=str, default="v1",
                        help="mlcfg config_version this run should compile against.")
    args = parser.parse_args(argv)
    return PipelineConfig(
        write_to_onelake=not args.dry_run,
        predictions_dir=None,
        forecast_weeks=0,  # design pipeline doesn't forecast
        config_version=args.config_version,
    )


def main(argv: list[str] | None = None) -> int:
    config = _parse_args(argv or sys.argv[1:])
    try:
        run_design(config)
    except OneLakeUnavailable as exc:
        print(f"[design] OneLake unavailable: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"[design] pipeline aborted: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
