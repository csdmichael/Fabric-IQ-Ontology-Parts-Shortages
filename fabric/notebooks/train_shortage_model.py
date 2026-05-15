from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Train shortage prediction model from generated Fabric dataset.')
    parser.add_argument(
      '--input-file',
      type=Path,
      default=Path('fabric/output/ecc.zspm_shortages.csv'),
      help='Path to shortages CSV dataset.'
    )
    parser.add_argument(
      '--target-accuracy',
      type=float,
      default=0.95,
      help='Desired model accuracy threshold.'
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    df = pd.read_csv(args.input_file)

    feature_columns = [
        'material_id',
        'supplier_id',
        'plant',
        'demand_qty',
        'onhand_qty',
        'lead_time_days',
        'quality_risk_score',
        'logistics_risk_score',
        'shortage_probability'
    ]

    target_column = 'is_shortage'

    X = df[feature_columns]
    y = df[target_column]

    categorical_features = ['material_id', 'supplier_id', 'plant']
    numeric_features = [
        'demand_qty',
        'onhand_qty',
        'lead_time_days',
        'quality_risk_score',
        'logistics_risk_score',
        'shortage_probability'
    ]

    preprocessor = ColumnTransformer(
        transformers=[
            ('categorical', OneHotEncoder(handle_unknown='ignore'), categorical_features),
            ('numeric', 'passthrough', numeric_features)
        ]
    )

    model = Pipeline(
        steps=[
            ('preprocess', preprocessor),
            ('classifier', RandomForestClassifier(n_estimators=180, random_state=42, class_weight='balanced'))
        ]
    )

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    model.fit(X_train, y_train)
    predictions = model.predict(X_test)

    accuracy = accuracy_score(y_test, predictions)
    print(f'Accuracy: {accuracy:.4f}')
    print(classification_report(y_test, predictions))

    if accuracy < args.target_accuracy:
        print('Target not reached. Continue tuning and include SPM feedback features for improved precision.')
    else:
        print('Target reached. Promote model candidate for evaluation in Fabric pipeline.')


if __name__ == '__main__':
    main()
