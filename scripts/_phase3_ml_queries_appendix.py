"""Append-target helper: contains the new ML topic / config query functions added in Phase 3.

This file is appended verbatim to api/onelake_queries.py by scripts/_append_ml_queries.py
so we get one clean diff without an oversized create_file payload.
"""

# ---------------------------------------------------------------------------
# ML model registry, training outputs, performance, efficiency, config
# ---------------------------------------------------------------------------

def _active_model_version_id(client, task: str | None = None) -> str | None:
    """Latest model_version_id whose status='active'. Returns None when empty.

    When ``task`` is supplied we only consider rows where the registry's task
    matches. The UI usually wants the most recent active version regardless of
    task (we tag every prediction row with the version that produced it).
    """
    if task:
        row = client.query_one(
            """
            SELECT TOP 1 model_version_id
            FROM dbo.ml_model_registry
            WHERE status = 'active' AND task = ?
            ORDER BY trained_at DESC
            """,
            params=(task,),
            ttl=30,
        )
    else:
        row = client.query_one(
            """
            SELECT TOP 1 model_version_id
            FROM dbo.ml_model_registry
            WHERE status = 'active'
            ORDER BY trained_at DESC
            """,
            ttl=30,
        )
    return str(row["model_version_id"]) if row and row.get("model_version_id") else None


def get_model_registry(limit: int = 50) -> list[dict[str, Any]]:
    """Latest entries from dbo.ml_model_registry, newest first."""
    client = get_client()
    rows = client.query(
        f"""
        SELECT TOP {int(limit)}
            model_version_id,
            task,
            model_id,
            algorithm,
            hyperparams_json,
            ensemble_weight,
            artifact_path,
            trained_at,
            trained_rows,
            config_version,
            metrics_json,
            status,
            parent_version_id
        FROM dbo.ml_model_registry
        ORDER BY trained_at DESC
        """,
        ttl=30,
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "modelVersionId": str(r.get("model_version_id") or ""),
                "task": str(r.get("task") or ""),
                "modelId": str(r.get("model_id") or ""),
                "algorithm": str(r.get("algorithm") or ""),
                "hyperparams": str(r.get("hyperparams_json") or "{}"),
                "ensembleWeight": round(_to_float(r.get("ensemble_weight", 1.0)), 4),
                "artifactPath": str(r.get("artifact_path") or ""),
                "trainedAt": _utc_iso(r["trained_at"]) if r.get("trained_at") else None,
                "trainedRows": _to_int(r.get("trained_rows", 0)),
                "configVersion": str(r.get("config_version") or ""),
                "metricsJson": str(r.get("metrics_json") or "{}"),
                "status": str(r.get("status") or ""),
                "parentVersionId": str(r.get("parent_version_id") or "") or None,
            }
        )
    return out


def get_feature_importance(top_n: int = 25) -> list[dict[str, Any]]:
    """Feature importance for the latest active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        f"""
        SELECT TOP {int(top_n)}
            model_version_id, task, feature_name, importance_score, rank
        FROM dbo.ml_feature_importance
        WHERE model_version_id = ?
        ORDER BY importance_score DESC
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "feature": str(r.get("feature_name") or ""),
            "score": round(_to_float(r.get("importance_score", 0)), 6),
            "rank": _to_int(r.get("rank", 0)),
        }
        for r in rows
    ]


def get_coefficient_matrix(limit: int = 200) -> list[dict[str, Any]]:
    """Coefficient matrix rows for the latest active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        f"""
        SELECT TOP {int(limit)}
            model_version_id, task, feature_name, target_class, coefficient_value
        FROM dbo.ml_coefficient_matrix
        WHERE model_version_id = ?
        ORDER BY ABS(coefficient_value) DESC
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "xFeature": str(r.get("feature_name") or ""),
            "yFeature": str(r.get("target_class") or ""),
            "coefficient": round(_to_float(r.get("coefficient_value", 0)), 6),
        }
        for r in rows
    ]


def get_selected_features() -> list[dict[str, Any]]:
    """Selected/dropped features for the latest active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT model_version_id, task, feature_name, retained, reason
        FROM dbo.ml_selected_features
        WHERE model_version_id = ?
        ORDER BY task, feature_name
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "feature": str(r.get("feature_name") or ""),
            "retained": bool(r.get("retained")),
            "reason": str(r.get("reason") or ""),
        }
        for r in rows
    ]


def get_training_metrics() -> list[dict[str, Any]]:
    """Training metrics (accuracy / f1 / mae / r2 etc.) for active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT model_version_id, task, metric_name, observed_value, target_value, split
        FROM dbo.ml_training_metrics
        WHERE model_version_id = ?
        ORDER BY task, metric_name
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "metric": str(r.get("metric_name") or ""),
            "observed": round(_to_float(r.get("observed_value", 0)), 6),
            "target": round(_to_float(r.get("target_value", 0)), 6),
            "split": str(r.get("split") or ""),
        }
        for r in rows
    ]


def get_ml_efficiency() -> list[dict[str, Any]]:
    """Latency + throughput observations for the latest active model_version_id."""
    client = get_client()
    version_id = _active_model_version_id(client)
    if not version_id:
        return []
    rows = client.query(
        """
        SELECT model_version_id, task, evaluation_date, latency_p50_ms, latency_p95_ms, throughput_rps
        FROM dbo.ml_efficiency
        WHERE model_version_id = ?
        ORDER BY task
        """,
        params=(version_id,),
        ttl=60,
    )
    return [
        {
            "modelVersionId": str(r.get("model_version_id") or ""),
            "task": str(r.get("task") or ""),
            "evaluationDate": _utc_iso(r["evaluation_date"]) if r.get("evaluation_date") else None,
            "latencyP50Ms": round(_to_float(r.get("latency_p50_ms", 0)), 3),
            "latencyP95Ms": round(_to_float(r.get("latency_p95_ms", 0)), 3),
            "throughputRps": round(_to_float(r.get("throughput_rps", 0)), 2),
        }
        for r in rows
    ]


def get_ml_problems() -> list[dict[str, Any]]:
    """Derive the 'ML problems' catalogue from the active model registry.

    Each row in dbo.ml_model_registry represents one trained ensemble member
    for a task (forecast / risk / recommender). We collapse them into one row
    per task so the UI's ``mlProblems`` view shows a single card per problem.
    """
    client = get_client()
    rows = client.query(
        """
        SELECT
            task,
            COUNT(*)                                AS member_count,
            MAX(trained_at)                         AS last_trained_at,
            MAX(model_version_id)                   AS latest_version_id,
            STRING_AGG(algorithm, ' + ')            AS algos
        FROM dbo.ml_model_registry
        WHERE status = 'active'
        GROUP BY task
        ORDER BY task
        """,
        ttl=30,
    )
    titles = {
        "demand_forecast": ("Forecasting", "Predict next-horizon shortage demand", ["forecast_qty", "MAE", "R2"]),
        "risk_classifier": ("Risk Classification", "Predict shortage risk and severity", ["risk_score", "risk_band", "F1"]),
        "action_recommender": ("Recommendation", "Rank action paths and expected impact", ["recommended_path", "expected_impact_usd"]),
    }
    out: list[dict[str, Any]] = []
    for r in rows:
        task = str(r.get("task") or "")
        title, objective, outputs = titles.get(
            task, (task.replace("_", " ").title(), "", [])
        )
        out.append(
            {
                "task": task,
                "title": title,
                "objective": objective,
                "algorithm": str(r.get("algos") or ""),
                "memberCount": _to_int(r.get("member_count", 0)),
                "latestVersionId": str(r.get("latest_version_id") or ""),
                "lastTrainedUtc": _utc_iso(r["last_trained_at"]) if r.get("last_trained_at") else None,
                "outputs": outputs,
            }
        )
    return out


def get_ml_performance_v2() -> list[dict[str, Any]]:
    """Performance rows from dbo.ml_performance (preferred over the derived view).

    Falls back to the derived `get_ml_performance` aggregator when the new
    table is empty so the UI still has signal during the first deploy window
    after Phase 2 lands but before the first run_pipeline execution.
    """
    client = get_client()
    version_id = _active_model_version_id(client)
    if version_id:
        rows = client.query(
            """
            SELECT model_version_id, task, evaluation_date, metric_name, observed_value
            FROM dbo.ml_performance
            WHERE model_version_id = ?
            ORDER BY task, metric_name
            """,
            params=(version_id,),
            ttl=60,
        )
        if rows:
            return [
                {
                    "modelVersionId": str(r.get("model_version_id") or ""),
                    "task": str(r.get("task") or ""),
                    "evaluationDate": _utc_iso(r["evaluation_date"]) if r.get("evaluation_date") else None,
                    "metric": str(r.get("metric_name") or ""),
                    "value": round(_to_float(r.get("observed_value", 0)), 6),
                }
                for r in rows
            ]
    # Fallback to derived aggregates so the UI never goes empty in the gap
    # between Phase 2 deploy and first scheduled run.
    return get_ml_performance()


# ---------------------------------------------------------------------------
# Customer-editable ML configuration (mlcfg.*)
# ---------------------------------------------------------------------------

def _active_config_version(client) -> str:
    row = client.query_one(
        """
        SELECT TOP 1 config_version
        FROM dbo.ml_config_model_selection
        WHERE is_active = 1
        ORDER BY created_at DESC
        """,
        ttl=30,
    )
    if row and row.get("config_version"):
        return str(row["config_version"])
    return "v1"


def get_ml_config_model_selection() -> list[dict[str, Any]]:
    client = get_client()
    rows = client.query(
        """
        SELECT
            config_version, task, model_id, algorithm, hyperparams_json,
            ensemble_weight, is_active, notes, created_at, updated_by
        FROM dbo.ml_config_model_selection
        ORDER BY task, model_id
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "task": str(r.get("task") or ""),
            "modelId": str(r.get("model_id") or ""),
            "algorithm": str(r.get("algorithm") or ""),
            "hyperparams": str(r.get("hyperparams_json") or "{}"),
            "ensembleWeight": round(_to_float(r.get("ensemble_weight", 1.0)), 4),
            "isActive": bool(r.get("is_active")),
            "notes": str(r.get("notes") or ""),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]


def get_ml_config_feature_engineering() -> list[dict[str, Any]]:
    client = get_client()
    rows = client.query(
        """
        SELECT
            config_version, task, feature_name, source_table, transform_expr,
            include_in_model, fill_default, is_active, created_at, updated_by
        FROM dbo.ml_config_feature_engineering
        ORDER BY task, feature_name
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "task": str(r.get("task") or ""),
            "featureName": str(r.get("feature_name") or ""),
            "sourceTable": str(r.get("source_table") or ""),
            "transformExpr": str(r.get("transform_expr") or ""),
            "includeInModel": bool(r.get("include_in_model")),
            "fillDefault": _to_float(r.get("fill_default", 0)),
            "isActive": bool(r.get("is_active")),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]


def get_ml_config_action_paths() -> list[dict[str, Any]]:
    client = get_client()
    rows = client.query(
        """
        SELECT
            config_version, severity, path_code, path_label, expected_impact_usd,
            is_active, created_at, updated_by
        FROM dbo.ml_config_action_paths
        ORDER BY severity
        """,
        ttl=30,
    )
    return [
        {
            "configVersion": str(r.get("config_version") or ""),
            "severity": str(r.get("severity") or ""),
            "pathCode": str(r.get("path_code") or ""),
            "pathLabel": str(r.get("path_label") or ""),
            "expectedImpactUsd": round(_to_float(r.get("expected_impact_usd", 0)), 2),
            "isActive": bool(r.get("is_active")),
            "createdAt": _utc_iso(r["created_at"]) if r.get("created_at") else None,
            "updatedBy": str(r.get("updated_by") or ""),
        }
        for r in rows
    ]
