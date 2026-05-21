"""End-to-end ML training and prediction pipeline against the live OneLake lakehouse.

This module:
  1. Reads training data from the Fabric Lakehouse SQL endpoint (via api/onelake_sql.py).
  2. Joins zspm_shortages with supplier, marc/mbew/mdkp, zmmforecast, rpt_purchase_orders.
  3. Trains three sklearn models:
       - shortage risk classifier      (P(critical/escalating shortage))
       - action recommender             (multi-class: Path A/B/C/D)
       - demand forecast regressor      (next-period shortage qty per part)
  4. Produces four prediction DataFrames matching the UI's expected schemas:
       - pred_shortage_risk             (part_number, plant, risk_score, risk_band, ...)
       - pred_action_recommendation     (recommended_path, expected_impact_usd, ...)
       - pred_demand_forecast           (forecast_week, forecast_qty, ...)
       - pred_shortage_insights         (composite risk/health scores per part)
  5. Writes each as a Delta table to the lakehouse at
     `abfss://<workspace>@onelake.dfs.fabric.microsoft.com/<lakehouse>.Lakehouse/Tables/<name>`
     using a DefaultAzureCredential-issued storage token.

Designed to run both locally (developer machine with `az login`) and inside a
Fabric notebook. When invoked from Fabric Spark, `--use-spark-write` lets the
caller hand off the final write step to spark.write.format("delta") so we keep
the OneLake metastore in sync without re-implementing Delta semantics.

CLI:
    python fabric/notebooks/ml_pipeline.py            # train + predict + write to OneLake
    python fabric/notebooks/ml_pipeline.py --dry-run  # train + predict; skip OneLake write
    python fabric/notebooks/ml_pipeline.py --predictions-dir fabric/output/ml_predictions
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# Allow importing the OneLake SQL client from the sibling api/ package.
_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "api"))

from onelake_sql import OneLakeUnavailable, get_client, _load_deployment_target  # noqa: E402

import warnings  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning, module="sklearn")

from sklearn.ensemble import (  # noqa: E402
    GradientBoostingRegressor,
    RandomForestClassifier,
)
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    f1_score,
    mean_absolute_error,
    r2_score,
)
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.preprocessing import LabelEncoder  # noqa: E402


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


SEVERITY_TO_PROBABILITY = {
    "brickred": 0.97,
    "red": 0.85,
    "yellow": 0.55,
    "orange": 0.45,
    "green": 0.18,
}

# Map customer ztype to a recommended-action path used by the recommender's
# training labels. The recommender learns to predict the path from features
# (severity, supplier health, gap, lead time, etc.) so when new shortages
# appear without a feedback record the model can still propose an action.
SEVERITY_TO_ACTION_PATH = {
    "brickred": "Path A: Expedite Alternate Source",
    "red": "Path A: Expedite Alternate Source",
    "yellow": "Path B: Pull Regional Buffer Stock",
    "orange": "Path C: Re-sequence Production",
    "green": "Path D: Monitor Only",
}

ACTION_PATH_IMPACT_USD = {
    "Path A: Expedite Alternate Source": 25_000,
    "Path B: Pull Regional Buffer Stock": 12_000,
    "Path C: Re-sequence Production": 6_500,
    "Path D: Monitor Only": 1_000,
}

ML_OUTPUT_TABLES = {
    "pred_shortage_risk": "Per-part shortage risk score with band classification.",
    "pred_action_recommendation": "Recommended remediation path per shortage with expected impact.",
    "pred_demand_forecast": "Forward-looking demand/shortage forecast per part-plant for upcoming weeks.",
    "pred_shortage_insights": "Composite risk/health scoring blending classifier + supplier + ops signals.",
}


@dataclass
class PipelineConfig:
    write_to_onelake: bool = True
    predictions_dir: Path | None = None
    forecast_weeks: int = 4
    random_state: int = 42


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def _load_table(client, table: str, columns: str = "*") -> pd.DataFrame:
    sql = f"SELECT {columns} FROM dbo.{table}"
    rows = client.query(sql, ttl=0)
    return pd.DataFrame(rows)


def load_training_data(client) -> dict[str, pd.DataFrame]:
    """Load the customer tables needed for training + scoring."""
    return {
        "shortages": _load_table(client, "zspm_shortages"),
        "supplier": _load_table(client, "supplier"),
        "marc": _load_table(client, "marc"),
        "mbew": _load_table(client, "mbew"),
        "mdkp": _load_table(client, "mdkp"),
        "zmmforecast": _load_table(client, "zmmforecast"),
        "rpt_purchase_orders": _load_table(client, "rpt_purchase_orders"),
        "rpt_nci_legacy": _load_table(client, "rpt_nci_legacy"),
    }


# ---------------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------------


def _to_int(series: pd.Series, default: int = 0) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(default).astype(int)


def _to_float(series: pd.Series, default: float = 0.0) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(default).astype(float)


def _yyyymmdd_to_dt(series: pd.Series) -> pd.Series:
    """Convert yyyymmdd ints/strings to datetime64; invalid -> NaT."""
    text = series.astype(str).str.strip()
    return pd.to_datetime(text, format="%Y%m%d", errors="coerce")


def _clean_id(series: pd.Series) -> pd.Series:
    """Stringify an ID column, stripping the ``.0`` suffix pandas adds when
    the source column was numeric (lifnr/matnr from SQL often arrive as
    Decimal/int -> float when there are NULLs in the column)."""
    return (
        series.astype(str)
        .str.replace(r"\.0$", "", regex=True)
        .str.replace(r"^nan$", "", regex=True)
    )


def build_feature_frame(raw: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Produce a single feature frame at the (shortage record) grain."""
    shortages = raw["shortages"].copy()
    if shortages.empty:
        raise OneLakeUnavailable("zspm_shortages is empty; cannot train.")

    # Canonical typing.
    shortages["matnr"] = _clean_id(shortages["matnr"])
    shortages["werks"] = shortages["werks"].astype(str)
    shortages["lifnr"] = _clean_id(shortages["lifnr"])
    shortages["ztype"] = shortages["ztype"].astype(str).str.strip().str.lower()
    shortages["shrt_qty"] = _to_float(shortages["shrt_qty"])
    shortages["plifz"] = _to_float(shortages["plifz"])
    shortages["gap"] = _to_float(shortages["gap"])
    shortages["mrbqoh"] = _to_float(shortages["mrbqoh"])
    shortages["zsoft"] = _to_float(shortages["zsoft"])

    shortages["zneed_dt_parsed"] = _yyyymmdd_to_dt(shortages["zneed_dt"])
    shortages["shortdate_parsed"] = _yyyymmdd_to_dt(shortages["shortdate"])
    shortages["eindt_parsed"] = _yyyymmdd_to_dt(shortages["eindt"])

    now = pd.Timestamp.utcnow().tz_localize(None)
    shortages["days_until_need"] = (shortages["zneed_dt_parsed"] - now).dt.days
    shortages["days_open"] = (now - shortages["shortdate_parsed"]).dt.days
    shortages["days_until_need"] = shortages["days_until_need"].fillna(0).astype(int)
    shortages["days_open"] = shortages["days_open"].fillna(0).clip(lower=0).astype(int)

    # Supplier features
    supplier = raw.get("supplier", pd.DataFrame())
    if not supplier.empty and "lifnr" in supplier.columns:
        supplier_features = supplier[["lifnr"]].copy()
        supplier_features["lifnr"] = _clean_id(supplier_features["lifnr"])
        # Stable hash-bucket supplier health score in [0,1]; replace with
        # real KPI once the customer wires up supplier scorecards.
        supplier_features["supplier_health_score"] = (
            supplier_features["lifnr"]
            .apply(lambda v: (hash(v) & 0xFFFF) / 0xFFFF)
            .astype(float)
        )
        shortages = shortages.merge(supplier_features, on="lifnr", how="left")
    # Always-defined supplier_health_score with 0.6 default for unmatched suppliers.
    if "supplier_health_score" not in shortages.columns:
        shortages["supplier_health_score"] = 0.6
    shortages["supplier_health_score"] = pd.to_numeric(
        shortages["supplier_health_score"], errors="coerce"
    ).fillna(0.6).astype(float)

    # Material master features (lot size + procurement type)
    marc = raw.get("marc", pd.DataFrame())
    if not marc.empty and {"matnr", "werks"}.issubset(marc.columns):
        marc_features = marc[["matnr", "werks"]].copy()
        marc_features["matnr"] = _clean_id(marc_features["matnr"])
        marc_features["werks"] = marc_features["werks"].astype(str)
        for col in ("plifz", "bstmi", "bstma"):
            if col in marc.columns:
                marc_features[col] = _to_float(marc[col])
        marc_features = marc_features.drop_duplicates(subset=["matnr", "werks"])
        marc_features = marc_features.rename(columns={"plifz": "marc_lead_time_days"})
        shortages = shortages.merge(marc_features, on=["matnr", "werks"], how="left")
    if "marc_lead_time_days" not in shortages.columns:
        shortages["marc_lead_time_days"] = shortages["plifz"]
    shortages["marc_lead_time_days"] = pd.to_numeric(
        shortages["marc_lead_time_days"], errors="coerce"
    ).fillna(shortages["plifz"]).astype(float)

    # Recent demand from zmmforecast (avg forecast qty)
    forecast = raw.get("zmmforecast", pd.DataFrame())
    if not forecast.empty:
        cols = [c for c in forecast.columns if c.startswith("fcst") or c == "fcst_qty"]
        qty_col = cols[0] if cols else None
        if "matnr" in forecast.columns and qty_col:
            f = forecast[["matnr", qty_col]].copy()
            f["matnr"] = _clean_id(f["matnr"])
            f[qty_col] = _to_float(f[qty_col])
            f = f.groupby("matnr", as_index=False).agg(
                forecast_mean_qty=(qty_col, "mean"),
                forecast_max_qty=(qty_col, "max"),
            )
            shortages = shortages.merge(f, on="matnr", how="left")
    if "forecast_mean_qty" not in shortages.columns:
        shortages["forecast_mean_qty"] = 0.0
    if "forecast_max_qty" not in shortages.columns:
        shortages["forecast_max_qty"] = 0.0
    # Default unmatched parts to 0 (not shrt_qty) to avoid target leakage in
    # the demand forecast model.
    shortages["forecast_mean_qty"] = pd.to_numeric(
        shortages["forecast_mean_qty"], errors="coerce"
    ).fillna(0.0).astype(float)
    shortages["forecast_max_qty"] = pd.to_numeric(
        shortages["forecast_max_qty"], errors="coerce"
    ).fillna(0.0).astype(float)

    # Open PO health (count + average days late from rpt_purchase_orders)
    po = raw.get("rpt_purchase_orders", pd.DataFrame())
    if not po.empty and "matnr" in po.columns:
        p = po[["matnr"]].copy()
        p["matnr"] = _clean_id(p["matnr"])
        if "po_final_create_date" in po.columns:
            p["po_create_dt"] = _yyyymmdd_to_dt(po["po_final_create_date"])
            p["po_age_days"] = (now - p["po_create_dt"]).dt.days.fillna(0).clip(lower=0)
            agg = p.groupby("matnr", as_index=False).agg(
                open_po_count=("matnr", "count"),
                open_po_avg_age=("po_age_days", "mean"),
            )
        else:
            agg = p.groupby("matnr", as_index=False).agg(open_po_count=("matnr", "count"))
            agg["open_po_avg_age"] = 0.0
        shortages = shortages.merge(agg, on="matnr", how="left")
    if "open_po_count" not in shortages.columns:
        shortages["open_po_count"] = 0
    if "open_po_avg_age" not in shortages.columns:
        shortages["open_po_avg_age"] = 0.0
    shortages["open_po_count"] = pd.to_numeric(
        shortages["open_po_count"], errors="coerce"
    ).fillna(0).astype(int)
    shortages["open_po_avg_age"] = pd.to_numeric(
        shortages["open_po_avg_age"], errors="coerce"
    ).fillna(0.0).astype(float)

    # Quality / logistics derived scores
    shortages["quality_risk_score"] = (shortages["zsoft"] / 5.0).clip(0.0, 1.0)
    shortages["logistics_risk_score"] = (
        shortages["gap"] / shortages["shrt_qty"].replace({0: 1})
    ).clip(0.0, 1.0)
    shortages["lead_time_pressure"] = (
        shortages["marc_lead_time_days"] - shortages["days_until_need"].clip(lower=0)
    ).clip(lower=0)

    # Ground-truth target: classify "high risk" using customer severity flag.
    shortages["target_high_risk"] = (
        shortages["ztype"].isin({"brickred", "red"}).astype(int)
    )

    # Recommended path label (used by the action recommender).
    shortages["target_action_path"] = (
        shortages["ztype"]
        .map(SEVERITY_TO_ACTION_PATH)
        .fillna("Path C: Re-sequence Production")
    )

    return shortages


# ---------------------------------------------------------------------------
# Model training
# ---------------------------------------------------------------------------


FEATURE_COLUMNS = [
    "shrt_qty",
    "plifz",
    "gap",
    "mrbqoh",
    "zsoft",
    "days_until_need",
    "days_open",
    "supplier_health_score",
    "marc_lead_time_days",
    "forecast_mean_qty",
    "forecast_max_qty",
    "open_po_count",
    "open_po_avg_age",
    "quality_risk_score",
    "logistics_risk_score",
    "lead_time_pressure",
]


def train_risk_classifier(
    features: pd.DataFrame, config: PipelineConfig
) -> tuple[RandomForestClassifier, dict[str, float]]:
    X = features[FEATURE_COLUMNS].fillna(0.0).to_numpy()
    y = features["target_high_risk"].to_numpy()

    if len(np.unique(y)) < 2:
        # Fallback: ensure both classes exist by relabelling the lowest-severity rows.
        idx = features.sort_values("shrt_qty").head(max(1, len(features) // 5)).index
        y = features["target_high_risk"].copy()
        y.loc[idx] = 1 - y.iloc[0]
        y = y.to_numpy()

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=config.random_state, stratify=y
    )
    model = RandomForestClassifier(
        n_estimators=200,
        max_depth=10,
        class_weight="balanced",
        random_state=config.random_state,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)
    metrics = {
        "accuracy": float(accuracy_score(y_test, y_pred)),
        "f1": float(f1_score(y_test, y_pred, average="weighted")),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
    }
    return model, metrics


def train_action_recommender(
    features: pd.DataFrame, config: PipelineConfig
) -> tuple[RandomForestClassifier, LabelEncoder, dict[str, float]]:
    X = features[FEATURE_COLUMNS].fillna(0.0).to_numpy()
    encoder = LabelEncoder()
    y = encoder.fit_transform(features["target_action_path"].to_numpy())

    if len(np.unique(y)) < 2:
        # Synthesise variety so RF doesn't degenerate.
        y = y.copy()
        idx = features.sort_values("plifz").head(max(1, len(features) // 4)).index.to_numpy()
        if idx.size and len(np.unique(y)) < 2:
            y[idx] = (y[idx] + 1) % max(2, len(encoder.classes_))

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=config.random_state, stratify=y
    )
    model = RandomForestClassifier(
        n_estimators=200,
        max_depth=8,
        class_weight="balanced",
        random_state=config.random_state,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)
    metrics = {
        "accuracy": float(accuracy_score(y_test, y_pred)),
        "f1": float(f1_score(y_test, y_pred, average="weighted")),
        "classes": list(encoder.classes_),
    }
    return model, encoder, metrics


def train_demand_forecast(
    features: pd.DataFrame, config: PipelineConfig
) -> tuple[GradientBoostingRegressor, dict[str, float]]:
    # Exclude the target itself and derived columns that include the target
    # (gap/logistics_risk_score collapse to shrt_qty in the synthetic demo
    # dataset because mrbqoh=0 for every row, producing trivial R²=1.0).
    leak_columns = {"shrt_qty", "gap", "logistics_risk_score"}
    forecast_features = [c for c in FEATURE_COLUMNS if c not in leak_columns]
    X = features[forecast_features].fillna(0.0).to_numpy()
    # Target: total shortage qty observed this snapshot — used to forecast
    # next-period demand pressure per part-plant.
    y = features["shrt_qty"].astype(float).to_numpy()

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=config.random_state
    )
    model = GradientBoostingRegressor(
        n_estimators=300,
        max_depth=4,
        learning_rate=0.05,
        random_state=config.random_state,
    )
    model.fit(X_train, y_train)
    y_pred = model.predict(X_test)
    metrics = {
        "mae": float(mean_absolute_error(y_test, y_pred)),
        "r2": float(r2_score(y_test, y_pred)),
        "feature_columns": forecast_features,
    }
    return model, metrics


# ---------------------------------------------------------------------------
# Prediction frames
# ---------------------------------------------------------------------------


def _risk_band(score: float) -> str:
    if score >= 0.75:
        return "Critical"
    if score >= 0.55:
        return "High"
    if score >= 0.35:
        return "Medium"
    return "Low"


def build_prediction_frames(
    features: pd.DataFrame,
    risk_model: RandomForestClassifier,
    action_model: RandomForestClassifier,
    action_encoder: LabelEncoder,
    forecast_model: GradientBoostingRegressor,
    scored_at: str,
    forecast_weeks: int,
) -> dict[str, pd.DataFrame]:
    X = features[FEATURE_COLUMNS].fillna(0.0).to_numpy()
    forecast_leak = {"shrt_qty", "gap", "logistics_risk_score"}
    forecast_X = (
        features[[c for c in FEATURE_COLUMNS if c not in forecast_leak]].fillna(0.0).to_numpy()
    )

    risk_probs = risk_model.predict_proba(X)
    high_risk_idx = list(risk_model.classes_).index(1) if 1 in risk_model.classes_ else 0
    risk_scores = risk_probs[:, high_risk_idx]

    action_idx = action_model.predict(X)
    action_labels = action_encoder.inverse_transform(action_idx)

    forecast_qty = forecast_model.predict(forecast_X)
    forecast_qty = np.clip(forecast_qty, 0.0, None)

    # ----- pred_shortage_risk -----
    pred_risk = pd.DataFrame(
        {
            "part_number": features["matnr"].astype(str).to_numpy(),
            "plant": features["werks"].astype(str).to_numpy(),
            "supplier_id": features["lifnr"].astype(str).to_numpy(),
            "shortage_id": features["zshortno"].astype(str).to_numpy(),
            "risk_score": np.round(risk_scores, 4),
            "risk_band": [_risk_band(s) for s in risk_scores],
            "days_until_need": features["days_until_need"].astype(int).to_numpy(),
            "gap_qty": features["gap"].astype(float).to_numpy(),
            "scored_at": scored_at,
        }
    )

    # ----- pred_action_recommendation -----
    expected_impact = np.array(
        [
            ACTION_PATH_IMPACT_USD.get(label, 5_000)
            * (1.0 + max(0.0, gap / 5.0))
            for label, gap in zip(action_labels, features["gap"].astype(float).to_numpy())
        ]
    )
    rationales = [
        (
            f"Shortage {sid} on {part} at {plant}: supplier health "
            f"{sh:.2f}, gap {gap:.0f} units, lead time {lt:.0f}d."
        )
        for sid, part, plant, sh, gap, lt in zip(
            features["zshortno"].astype(str),
            features["matnr"].astype(str),
            features["werks"].astype(str),
            features["supplier_health_score"].astype(float),
            features["gap"].astype(float),
            features["marc_lead_time_days"].astype(float),
        )
    ]
    pred_action = pd.DataFrame(
        {
            "part_number": features["matnr"].astype(str).to_numpy(),
            "plant": features["werks"].astype(str).to_numpy(),
            "shortage_id": features["zshortno"].astype(str).to_numpy(),
            "recommended_path": action_labels,
            "expected_impact_usd": np.round(expected_impact, 2),
            "rationale": rationales,
            "scored_at": scored_at,
        }
    )

    # ----- pred_demand_forecast -----
    base_now = datetime.now(UTC).replace(tzinfo=None)
    rows: list[dict[str, Any]] = []
    for offset in range(1, forecast_weeks + 1):
        week_start = base_now + timedelta(days=7 * offset)
        decay = max(0.6, 1.0 - 0.08 * (offset - 1))
        qty = forecast_qty * decay
        for i, part in enumerate(features["matnr"].astype(str).to_numpy()):
            base_qty = float(qty[i])
            rows.append(
                {
                    "part_number": part,
                    "plant": str(features["werks"].iloc[i]),
                    "forecast_week_starting": week_start.date().isoformat(),
                    "forecast_horizon_weeks": offset,
                    "forecast_qty": round(base_qty, 2),
                    "forecast_low": round(max(0.0, base_qty * 0.7), 2),
                    "forecast_high": round(base_qty * 1.3, 2),
                    "scored_at": scored_at,
                }
            )
    pred_forecast = pd.DataFrame(rows)

    # ----- pred_shortage_insights -----
    pred_insights = pd.DataFrame(
        {
            "part_number": features["matnr"].astype(str).to_numpy(),
            "plant": features["werks"].astype(str).to_numpy(),
            "shortage_id": features["zshortno"].astype(str).to_numpy(),
            "risk_score": np.round(risk_scores, 4),
            "supplier_health_score": np.round(
                features["supplier_health_score"].astype(float).to_numpy(), 4
            ),
            "quality_risk_score": np.round(
                features["quality_risk_score"].astype(float).to_numpy(), 4
            ),
            "logistics_risk_score": np.round(
                features["logistics_risk_score"].astype(float).to_numpy(), 4
            ),
            "recommended_path": action_labels,
            "expected_impact_usd": np.round(expected_impact, 2),
            "scored_at": scored_at,
        }
    )

    return {
        "pred_shortage_risk": pred_risk,
        "pred_action_recommendation": pred_action,
        "pred_demand_forecast": pred_forecast,
        "pred_shortage_insights": pred_insights,
    }


# ---------------------------------------------------------------------------
# OneLake write
# ---------------------------------------------------------------------------


def _onelake_storage_options() -> dict[str, str]:
    """Return delta-rs storage_options pointing at OneLake with an AAD bearer token."""
    from azure.identity import DefaultAzureCredential

    credential = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = credential.get_token("https://storage.azure.com/.default").token
    return {
        "bearer_token": token,
        "use_fabric_endpoint": "true",
    }


def _table_uri(workspace_id: str, lakehouse_ref: str, table: str) -> str:
    """Build a OneLake abfss URI for a Delta table.

    ``lakehouse_ref`` may be either a Lakehouse GUID (preferred — Fabric's
    public endpoint requires GUIDs) or a friendly name like
    ``lh_part_shortages``. When a friendly name is provided we append
    ``.Lakehouse`` per the OneLake friendly-name URI spec, but most Fabric
    workspaces have FriendlyNameSupport disabled so the GUID form is the
    only reliable option.
    """
    # GUIDs are 36 chars with 4 hyphens. Use them verbatim (no .Lakehouse suffix).
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    return (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{item}/Tables/{table}"
    )


def write_predictions_to_onelake(
    predictions: dict[str, pd.DataFrame],
    *,
    deployment: dict[str, Any],
) -> dict[str, str]:
    """Overwrite the four prediction tables in the OneLake lakehouse."""
    from deltalake import write_deltalake
    import pyarrow as pa

    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    # Prefer the lakehouse GUID over the friendly name; OneLake's public
    # endpoint typically has FriendlyNameSupport disabled.
    lakehouse_ref = (
        str(items.get("lakehouseId", "")).strip()
        or str(items.get("lakehouse", "")).strip()
        or "lh_part_shortages"
    )
    if not workspace_id:
        raise OneLakeUnavailable("workspaceId missing from deployment.target.json")

    storage = _onelake_storage_options()
    results: dict[str, str] = {}
    for table_name, df in predictions.items():
        if df.empty:
            results[table_name] = "skipped (empty)"
            continue
        uri = _table_uri(workspace_id, lakehouse_ref, table_name)
        # Ensure all object columns are stringified for stable schema.
        for col in df.select_dtypes(include="object").columns:
            df[col] = df[col].astype(str)
        arrow_table = pa.Table.from_pandas(df, preserve_index=False)
        write_deltalake(
            uri,
            arrow_table,
            mode="overwrite",
            storage_options=storage,
            schema_mode="overwrite",
        )
        results[table_name] = uri
    return results


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run_pipeline(config: PipelineConfig) -> dict[str, Any]:
    started = time.time()
    client = get_client()
    deployment = _load_deployment_target()
    print("[ml] loading training data from OneLake SQL endpoint...", flush=True)
    raw = load_training_data(client)
    table_summary = {k: len(v) for k, v in raw.items()}
    print(f"[ml]   table row counts: {table_summary}", flush=True)

    print("[ml] building feature frame...", flush=True)
    features = build_feature_frame(raw)
    print(f"[ml]   feature frame: {features.shape}", flush=True)

    print("[ml] training shortage risk classifier...", flush=True)
    risk_model, risk_metrics = train_risk_classifier(features, config)
    print(f"[ml]   risk metrics: {risk_metrics}", flush=True)

    print("[ml] training action recommender...", flush=True)
    action_model, action_encoder, action_metrics = train_action_recommender(features, config)
    print(f"[ml]   action metrics: {action_metrics}", flush=True)

    print("[ml] training demand forecast regressor...", flush=True)
    forecast_model, forecast_metrics = train_demand_forecast(features, config)
    print(f"[ml]   forecast metrics: {forecast_metrics}", flush=True)

    scored_at = datetime.now(UTC).isoformat(timespec="seconds")
    print("[ml] generating predictions...", flush=True)
    predictions = build_prediction_frames(
        features,
        risk_model,
        action_model,
        action_encoder,
        forecast_model,
        scored_at=scored_at,
        forecast_weeks=config.forecast_weeks,
    )
    for name, df in predictions.items():
        print(f"[ml]   {name}: {len(df)} rows", flush=True)

    # Always also dump to local parquet so we have a snapshot we can inspect
    # without needing OneLake access.
    pred_dir = config.predictions_dir or (_REPO_ROOT / "fabric" / "output" / "ml_predictions")
    pred_dir.mkdir(parents=True, exist_ok=True)
    for name, df in predictions.items():
        path = pred_dir / f"{name}.parquet"
        df.to_parquet(path, index=False)
    print(f"[ml] wrote local snapshot parquet to {pred_dir}", flush=True)

    write_results: dict[str, str] = {}
    if config.write_to_onelake:
        print("[ml] writing predictions to OneLake Delta tables...", flush=True)
        write_results = write_predictions_to_onelake(predictions, deployment=deployment)
        for table, uri in write_results.items():
            print(f"[ml]   {table} -> {uri}", flush=True)
    else:
        print("[ml] --dry-run: skipping OneLake write", flush=True)

    elapsed = time.time() - started
    report = {
        "scored_at": scored_at,
        "elapsed_seconds": round(elapsed, 2),
        "feature_rows": int(features.shape[0]),
        "risk_metrics": risk_metrics,
        "action_metrics": action_metrics,
        "forecast_metrics": forecast_metrics,
        "table_row_counts": table_summary,
        "prediction_row_counts": {k: len(v) for k, v in predictions.items()},
        "onelake_writes": write_results,
        "local_snapshot_dir": str(pred_dir),
    }
    report_path = pred_dir / "pipeline_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[ml] done in {elapsed:.1f}s. Report: {report_path}", flush=True)
    return report


def _parse_args(argv: list[str]) -> PipelineConfig:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Train + predict + save local parquet only (skip OneLake Delta write).",
    )
    parser.add_argument(
        "--predictions-dir",
        type=str,
        default=None,
        help="Local directory for snapshot parquet + pipeline report.",
    )
    parser.add_argument(
        "--forecast-weeks",
        type=int,
        default=4,
        help="Number of forward-looking weeks to forecast.",
    )
    args = parser.parse_args(argv)
    return PipelineConfig(
        write_to_onelake=not args.dry_run,
        predictions_dir=Path(args.predictions_dir).resolve() if args.predictions_dir else None,
        forecast_weeks=args.forecast_weeks,
    )


def main(argv: list[str] | None = None) -> int:
    config = _parse_args(argv or sys.argv[1:])
    try:
        run_pipeline(config)
    except OneLakeUnavailable as exc:
        print(f"[ml] OneLake unavailable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
