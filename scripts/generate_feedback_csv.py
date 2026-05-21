"""Generate a synthetic feedback CSV from an ML-ready shortages CSV.

Usage:
    python scripts/generate_feedback_csv.py <staged_dir>

Creates <staged_dir>/ecc.zspm_shortages_feedback.csv if it does not already
exist alongside ecc.zspm_shortages.csv in <staged_dir>.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd


def generate(staged_dir: Path) -> None:
    shortages_path = staged_dir / "ecc.zspm_shortages.csv"
    feedback_path = staged_dir / "ecc.zspm_shortages_feedback.csv"

    if not shortages_path.exists():
        print(f"Shortages CSV not found at {shortages_path}. Nothing to do.")
        return

    if feedback_path.exists():
        print(f"Feedback CSV already exists at {feedback_path}. Skipping.")
        return

    df = pd.read_csv(shortages_path)
    if "shortage_id" not in df.columns or "recommended_path" not in df.columns:
        print("Shortages CSV does not have ML-ready schema. Skipping feedback generation.")
        return

    rng = np.random.default_rng(42)
    sample = df.sample(frac=0.25, random_state=42).reset_index(drop=True)
    feedback = pd.DataFrame({
        "feedback_id": [f"FB-{i:08d}" for i in range(1, len(sample) + 1)],
        "shortage_id": sample["shortage_id"],
        "approved_path": sample["recommended_path"],
        "approved_by": rng.choice(["SPM-US", "SPM-APAC", "SPM-EMEA"], size=len(sample)),
        "comments": rng.choice(
            ["Approved", "Approved with expedite", "Need follow-up"],
            size=len(sample),
        ),
        "approved_at": (
            pd.to_datetime(sample["event_date"])
            + pd.to_timedelta(rng.integers(1, 96, size=len(sample)), unit="h")
        ),
        "outcome_status": rng.choice(
            ["resolved", "partially_resolved", "pending"],
            size=len(sample),
        ),
    })
    feedback.to_csv(feedback_path, index=False)
    print(f"Generated {len(feedback)} synthetic feedback rows at {feedback_path}.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: python {sys.argv[0]} <staged_dir>")
        sys.exit(1)
    generate(Path(sys.argv[1]))
