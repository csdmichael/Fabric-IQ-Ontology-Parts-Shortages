"""ML **prediction-only** pipeline — frequent-cadence inference.

Companion to ``ml_design_pipeline.py``. This module is the *scoring* half
of the MLOps split. It is intentionally cheap and idempotent so it can run
on a high-frequency schedule (e.g. hourly) without re-training.

What it does
------------
1. Loads the currently-active ``model_version_id`` from the Cosmos
   ``mloutput.ml_model_registry`` partition (``status='active'`` row,
   newest ``trained_at``).
2. Loads the joblib artifacts for each ensemble member from
   ``OneLake Files/ml_artifacts/<version_id>/<task>__<model_id>.joblib``.
3. Loads the current feature inputs (``dbo.zspm_shortages`` + neighbours
   — still in OneLake; only the ML outputs moved).
4. Scores into Cosmos ``mloutput`` tables ``pred_shortage_risk`` /
   ``pred_action_recommendation`` / ``pred_demand_forecast`` /
   ``pred_shortage_insights``.

What it does NOT do
-------------------
* No model fitting / training.
* No ``ml_model_registry`` writes.
* No ``ml_feature_importance`` / ``ml_training_metrics`` writes.
* No new ``model_version_id``.

If you want to change the active model, run ``ml_design_pipeline.py`` (or
the API's ``/mlops/redesign`` job which stages a new config_version and
the design pipeline picks it up).

CLI:
    python fabric/notebooks/ml_prediction_pipeline.py
    python fabric/notebooks/ml_prediction_pipeline.py --dry-run
    python fabric/notebooks/ml_prediction_pipeline.py --model-version-id <id>
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib

from ml_pipeline import (
    PipelineConfig,
    _REPO_ROOT,
    build_feature_frame,
    build_prediction_frames,
    load_training_data,
    write_predictions_to_onelake,
)
from ml_config import (
    Ensemble,
    TrainedMember,
    load_ml_config,
    refresh_sql_endpoint_metadata,
)
from onelake_sql import OneLakeUnavailable, get_client, _load_deployment_target


def _registry_rows() -> list[dict[str, Any]]:
    """Return every ``ml_model_registry`` row currently stored in Cosmos.

    Used by ``_resolve_active_version`` and ``_registry_members_for_version``
    to avoid hitting the OneLake SQL endpoint (the table no longer exists
    there).
    """
    try:
        from cosmos_writes import CONTAINER_MLOUTPUT, read_table  # local import
        return list(read_table(CONTAINER_MLOUTPUT, "ml_model_registry"))
    except Exception as exc:  # pragma: no cover - surfaced by caller
        raise RuntimeError(f"Failed to read ml_model_registry from Cosmos: {exc}") from exc


def _resolve_active_version(client, override: str | None) -> tuple[str, str]:
    """Return ``(model_version_id, config_version)`` to score with."""
    _ = client  # retained for backwards-compatible signature

    def _trained_at(r: dict[str, Any]) -> str:
        return str(r.get("trained_at") or r.get("recorded_at") or "")

    rows = _registry_rows()
    if override:
        matching = [r for r in rows if str(r.get("model_version_id") or "") == override]
        if not matching:
            raise RuntimeError(
                f"model_version_id={override!r} not found in ml_model_registry"
            )
        matching.sort(key=_trained_at, reverse=True)
        top = matching[0]
        return str(top["model_version_id"]), str(top.get("config_version") or "v1")

    active = [r for r in rows if str(r.get("status") or "").lower() == "active"]
    if not active:
        raise RuntimeError(
            "No active model_version_id in ml_model_registry. "
            "Run fabric/notebooks/ml_design_pipeline.py first."
        )
    active.sort(key=_trained_at, reverse=True)
    top = active[0]
    return str(top["model_version_id"]), str(top.get("config_version") or "v1")


def _registry_members_for_version(client, model_version_id: str) -> list[dict[str, Any]]:
    _ = client
    rows = _registry_rows()
    members = [r for r in rows if str(r.get("model_version_id") or "") == model_version_id]
    if not members:
        raise RuntimeError(
            f"No registry rows found for model_version_id={model_version_id!r}"
        )

    def _sort_key(r: dict[str, Any]) -> tuple[str, str]:
        return (str(r.get("task") or ""), str(r.get("model_id") or ""))

    members.sort(key=_sort_key)
    return [dict(r) for r in members]


def _onelake_file_system(workspace_id: str):
    from azure.identity import DefaultAzureCredential
    from azure.storage.filedatalake import DataLakeServiceClient

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    service = DataLakeServiceClient(
        account_url="https://onelake.dfs.fabric.microsoft.com",
        credential=cred,
    )
    return service.get_file_system_client(workspace_id)


def _load_artifact(file_system, artifact_path: str) -> dict[str, Any]:
    """Download a joblib blob from OneLake Files and deserialise it."""
    # artifact_path looks like:
    #   abfss://<workspace>@onelake.dfs.fabric.microsoft.com/<item>/Files/...
    # The DataLakeFileSystemClient is already scoped to <workspace>, so we
    # only need the path that comes after the '/' following the host.
    prefix = "onelake.dfs.fabric.microsoft.com/"
    if prefix in artifact_path:
        rel = artifact_path.split(prefix, 1)[1]
    else:
        rel = artifact_path
    file_client = file_system.get_file_client(rel)
    raw = file_client.download_file().readall()
    return joblib.load(io.BytesIO(raw))


def load_ensembles_from_registry(
    deployment: dict[str, Any],
    model_version_id: str,
    registry_rows: list[dict[str, Any]],
) -> dict[str, Ensemble]:
    """Reconstruct per-task ``Ensemble`` objects from joblib artifacts."""
    workspace_id = str(deployment.get("workspaceId", "")).strip()
    if not workspace_id:
        raise RuntimeError("workspaceId missing from deployment.target.json")
    file_system = _onelake_file_system(workspace_id)

    by_task: dict[str, list[TrainedMember]] = {}
    encoders: dict[str, Any] = {}
    for row in registry_rows:
        task = str(row.get("task") or "")
        model_id = str(row.get("model_id") or "")
        artifact_path = str(row.get("artifact_path") or "")
        if not task or not model_id or not artifact_path:
            continue
        blob = _load_artifact(file_system, artifact_path)
        try:
            hyperparams = json.loads(row.get("hyperparams_json") or "{}")
        except (TypeError, ValueError):
            hyperparams = {}
        weight_val = row.get("ensemble_weight")
        try:
            weight = float(weight_val) if weight_val is not None else 1.0
        except (TypeError, ValueError):
            weight = 1.0
        member = TrainedMember(
            model_id=model_id,
            algorithm=str(blob.get("algorithm") or row.get("algorithm") or ""),
            hyperparams=hyperparams,
            weight=weight,
            estimator=blob["estimator"],
            metrics={},
            feature_columns=list(blob.get("feature_columns") or []),
        )
        by_task.setdefault(task, []).append(member)
        if blob.get("encoder") is not None:
            encoders[task] = blob["encoder"]

    ensembles: dict[str, Ensemble] = {}
    for task, members in by_task.items():
        ensembles[task] = Ensemble(task=task, members=members, encoder=encoders.get(task))
    return ensembles


def run_prediction(config: PipelineConfig, *, model_version_override: str | None = None) -> dict[str, Any]:
    started = time.time()
    client = get_client()
    deployment = _load_deployment_target()

    model_version_id, config_version = _resolve_active_version(client, model_version_override)
    print(f"[predict] active model_version_id={model_version_id!r} (config_version={config_version!r})",
          flush=True)

    print("[predict] loading customer ML config...", flush=True)
    ml_config = load_ml_config(client, config_version=config_version)

    print("[predict] loading registry rows for the active version...", flush=True)
    registry_rows = _registry_members_for_version(client, model_version_id)

    print(f"[predict] loading {len(registry_rows)} joblib artifact(s) from OneLake Files...", flush=True)
    ensembles = load_ensembles_from_registry(deployment, model_version_id, registry_rows)
    for task, ens in ensembles.items():
        print(f"[predict]   {task}: {len(ens.members)} member(s)", flush=True)

    print("[predict] loading scoring data...", flush=True)
    raw = load_training_data(client)
    features = build_feature_frame(raw, ml_config)
    print(f"[predict]   feature frame: {features.shape}", flush=True)

    timings_ms: dict[str, list[float]] = {}
    scored_at = datetime.now(UTC).isoformat(timespec="seconds")
    print("[predict] scoring ensembles...", flush=True)
    predictions = build_prediction_frames(
        features, ensembles, ml_config,
        scored_at=scored_at, forecast_weeks=config.forecast_weeks,
        model_version_id=model_version_id, timings_ms=timings_ms,
    )
    for name, df in predictions.items():
        print(f"[predict]   {name}: {len(df)} rows", flush=True)

    pred_dir = config.predictions_dir or (_REPO_ROOT / "fabric" / "output" / "ml_predictions")
    pred_dir.mkdir(parents=True, exist_ok=True)
    for name, df in predictions.items():
        df.to_parquet(pred_dir / f"{name}.parquet", index=False)

    write_results: dict[str, str] = {}
    if config.write_to_onelake:
        print("[predict] writing pred_* tables to OneLake...", flush=True)
        write_results = write_predictions_to_onelake(predictions, deployment=deployment)
        for table, uri in write_results.items():
            print(f"[predict]   {table} -> {uri}", flush=True)
        print(f"[predict] {refresh_sql_endpoint_metadata(deployment)}", flush=True)
    else:
        print("[predict] --dry-run: skipping Cosmos writes", flush=True)

    elapsed = time.time() - started
    report = {
        "phase":                "predict",
        "model_version_id":     model_version_id,
        "config_version":       config_version,
        "scored_at":            scored_at,
        "elapsed_seconds":      round(elapsed, 2),
        "feature_rows":         int(features.shape[0]),
        "prediction_row_counts": {k: len(v) for k, v in predictions.items()},
        "onelake_writes":        write_results,
        "latency_ms_per_task":   {k: round(sum(v) / max(1, len(v)), 2) for k, v in timings_ms.items()},
    }
    report_dir = _REPO_ROOT / "fabric" / "output" / "ml_predictions"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "predict_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[predict] done in {elapsed:.1f}s. Report: {report_path}", flush=True)
    return report


def _parse_args(argv: list[str]) -> tuple[PipelineConfig, str | None]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Score and snapshot locally; skip OneLake writes.")
    parser.add_argument("--predictions-dir", type=str, default=None,
                        help="Local directory for snapshot parquet + report.")
    parser.add_argument("--forecast-weeks", type=int, default=4,
                        help="Number of forward-looking weeks to forecast.")
    parser.add_argument("--model-version-id", type=str, default=None,
                        help="Override the active model_version_id (debugging).")
    args = parser.parse_args(argv)
    cfg = PipelineConfig(
        write_to_onelake=not args.dry_run,
        predictions_dir=Path(args.predictions_dir).resolve() if args.predictions_dir else None,
        forecast_weeks=args.forecast_weeks,
        config_version="v1",  # ignored — resolved from the registry row
    )
    return cfg, (args.model_version_id or None)


def main(argv: list[str] | None = None) -> int:
    config, override = _parse_args(argv or sys.argv[1:])
    try:
        run_prediction(config, model_version_override=override)
    except OneLakeUnavailable as exc:
        print(f"[predict] OneLake unavailable: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"[predict] pipeline aborted: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
