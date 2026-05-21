"""One-off helper to regenerate the per-task wrapper notebooks for the new config-driven pipeline."""
import json
from pathlib import Path


def cell(kind: str, src: str) -> dict:
    base = {"metadata": {}, "source": src.splitlines(keepends=True)}
    if kind == "md":
        return {"cell_type": "markdown", **base}
    return {"cell_type": "code", "execution_count": None, "outputs": [], **base}


def nb(cells: list[dict]) -> dict:
    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


BOOT = """import sys
from pathlib import Path

for cand in (Path.cwd(), Path.cwd() / 'fabric' / 'notebooks',
             Path(__file__).parent if '__file__' in dir() else Path.cwd()):
    if (cand / 'ml_pipeline.py').exists():
        sys.path.insert(0, str(cand))
        break

from ml_pipeline import PipelineConfig, build_feature_frame, load_training_data, train_task
from ml_config import load_ml_config
from onelake_sql import get_client
"""


nb1 = nb([
    cell("md", "# 01 - Forecasting Pipeline (Demand Forecast Ensemble)\n\n"
               "Trains the per-part-plant demand-forecast ensemble that powers `dbo.pred_demand_forecast`.\n\n"
               "**Driven by OneLake config tables** (`mlcfg.ml_config_model_selection`, "
               "`mlcfg.ml_config_feature_engineering`, `mlcfg.ml_config_action_paths`). "
               "To retune the model the customer edits those rows via the Admin UI \u2014 no code change."),
    cell("code", BOOT),
    cell("code",
         "config = PipelineConfig(forecast_weeks=4, config_version='v1')\n"
         "client = get_client()\n"
         "ml_config = load_ml_config(client, config_version=config.config_version)\n\n"
         "print('Active demand_forecast members:')\n"
         "for spec in ml_config.active_models('demand_forecast'):\n"
         "    print(f'  - {spec.model_id} ({spec.algorithm}) weight={spec.ensemble_weight}')\n"),
    cell("code",
         "raw = load_training_data(client)\n"
         "features = build_feature_frame(raw, ml_config)\n"
         "print('feature frame shape:', features.shape)\n\n"
         "forecast_ensemble = train_task('demand_forecast', features, ml_config, config)\n"
         "for m in forecast_ensemble.members:\n"
         "    print(f'  {m.model_id} ({m.algorithm}) metrics={m.metrics}')\n"),
    cell("md", "## Run the full pipeline (write versioned artifacts to OneLake)\n\n"
               "Uncomment to train all three ensembles, upload joblib artifacts to "
               "`OneLake Files/ml_artifacts/<model_version_id>/`, register the run in "
               "`mlout.ml_model_registry`, and overwrite the four prediction tables."),
    cell("code",
         "# from ml_pipeline import run_pipeline\n"
         "# import json\n"
         "# report = run_pipeline(PipelineConfig(forecast_weeks=4, write_to_onelake=True, config_version='v1'))\n"
         "# print(json.dumps(report, indent=2, default=str))\n"),
])

nb2 = nb([
    cell("md", "# 02 - Risk Classification Pipeline (Shortage Risk Ensemble)\n\n"
               "Trains the shortage-risk ensemble that powers `dbo.pred_shortage_risk` and "
               "`dbo.pred_shortage_insights`.\n\n"
               "**Driven by OneLake config tables.** Add a row to `mlcfg.ml_config_model_selection` "
               "with `task='risk_classifier'` and `is_active=True` to add a member to the ensemble "
               "(weights are normalised at training time). To exclude a feature, set "
               "`include_in_model=False` in `mlcfg.ml_config_feature_engineering`."),
    cell("code", BOOT),
    cell("code",
         "config = PipelineConfig(config_version='v1')\n"
         "client = get_client()\n"
         "ml_config = load_ml_config(client, config_version=config.config_version)\n\n"
         "print('Active risk_classifier members:')\n"
         "for spec in ml_config.active_models('risk_classifier'):\n"
         "    print(f'  - {spec.model_id} ({spec.algorithm}) weight={spec.ensemble_weight}')\n"),
    cell("code",
         "raw = load_training_data(client)\n"
         "features = build_feature_frame(raw, ml_config)\n"
         "print('feature frame shape:', features.shape)\n\n"
         "risk_ensemble = train_task('risk_classifier', features, ml_config, config)\n"
         "for m in risk_ensemble.members:\n"
         "    print(f'  {m.model_id} ({m.algorithm}) metrics={m.metrics}')\n"),
    cell("code",
         "# Per-member feature importance (persisted version lives in mlout.ml_feature_importance per model_version_id).\n"
         "import pandas as pd\n"
         "primary = risk_ensemble.members[0]\n"
         "if hasattr(primary.estimator, 'feature_importances_'):\n"
         "    pd.DataFrame({\n"
         "        'feature': primary.feature_columns,\n"
         "        'importance': primary.estimator.feature_importances_,\n"
         "    }).sort_values('importance', ascending=False)\n"),
])

nb3 = nb([
    cell("md", "# 03 - Action Recommender Pipeline (Path A/B/C/D Ensemble)\n\n"
               "Trains the action-recommender ensemble that powers `dbo.pred_action_recommendation`.\n\n"
               "**Action paths and expected USD impact are read from `mlcfg.ml_config_action_paths`** \u2014 "
               "the customer can rename paths or adjust impact estimates by editing that table via the Admin UI."),
    cell("code", BOOT),
    cell("code",
         "config = PipelineConfig(config_version='v1')\n"
         "client = get_client()\n"
         "ml_config = load_ml_config(client, config_version=config.config_version)\n\n"
         "print('Active action_recommender members:')\n"
         "for spec in ml_config.active_models('action_recommender'):\n"
         "    print(f'  - {spec.model_id} ({spec.algorithm}) weight={spec.ensemble_weight}')\n\n"
         "print()\nprint('Severity -> path mapping (mlcfg.ml_config_action_paths):')\n"
         "for sev, label in ml_config.severity_to_path().items():\n"
         "    impact = ml_config.path_to_impact().get(label, 0.0)\n"
         "    print(f'  {sev:>10s} -> {label}  ($ {impact:,.0f})')\n"),
    cell("code",
         "raw = load_training_data(client)\n"
         "features = build_feature_frame(raw, ml_config)\n\n"
         "action_ensemble = train_task('action_recommender', features, ml_config, config)\n"
         "for m in action_ensemble.members:\n"
         "    print(f'  {m.model_id} ({m.algorithm}) metrics={m.metrics}')\n"),
])

base = Path(__file__).resolve().parents[1] / "fabric" / "notebooks"
(base / "01_forecasting_pipeline.ipynb").write_text(json.dumps(nb1, indent=1), encoding="utf-8")
(base / "02_risk_classification_pipeline.ipynb").write_text(json.dumps(nb2, indent=1), encoding="utf-8")
(base / "03_action_recommender_pipeline.ipynb").write_text(json.dumps(nb3, indent=1), encoding="utf-8")
for p in sorted(base.glob("0*.ipynb")):
    print(p.name, p.stat().st_size)
