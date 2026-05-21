"""End-to-end check of the API helper functions used by /lakehouse/query?topic=..."""
import sys, pathlib
root = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "api"))
from api import onelake_queries as q  # noqa: E402

print("active version:", q._active_model_version_id(q.get_client()))

for topic, fn in [
    ("featureImportance",   lambda: q.get_feature_importance(top_n=5)),
    ("coefficientMatrix",   lambda: q.get_coefficient_matrix(limit=5)),
    ("selectedFeatures",    lambda: q.get_selected_features()),
    ("trainingMetrics",     lambda: q.get_training_metrics()),
    ("modelRegistry",       lambda: q.get_model_registry(limit=3)),
    ("mlProblems",          lambda: q.get_ml_problems()),
]:
    try:
        rows = fn()
        print(f"\n[{topic}] {len(rows)} rows; first =", rows[0] if rows else "(empty)")
    except Exception as exc:  # noqa: BLE001
        print(f"\n[{topic}] EXCEPTION: {exc}")
