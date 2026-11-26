
"""Train WordFlow Personalization V2 using 5 behavioral features."""

import argparse
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA_PATH = (
    PROJECT_ROOT
    / "artifacts"
    / "personalization_evaluation"
    / "window_predictions.csv"
)

OUTPUT_PATH = (
    PROJECT_ROOT
    / "artifacts"
    / "wordflow_personalization_v2.joblib"
)

FEATURES_V2 = [
    "win_rate",
    "avg_guesses",
    "guess_variability",
    "avg_guess_time_ms",
    "hint_game_rate",
]

N_CLUSTERS = 3
RANDOM_STATE = 42

POLICY_TEMPLATES = {
    "needs_support": {
        "policy": "support",
        "difficulty_change": -1,
        "hint_strategy": "proactive_optional_hint",
    },
    "high_performance_hint_heavy": {
        "policy": "maintain",
        "difficulty_change": 0,
        "hint_strategy": "keep_hint_available",
    },
    "high_performance_hint_light": {
        "policy": "challenge",
        "difficulty_change": 1,
        "hint_strategy": "do_not_push_hint",
    },
}


def load_training_data():
    if not DATA_PATH.exists():
        raise FileNotFoundError(
            f"Training data not found: {DATA_PATH}"
        )

    df = pd.read_csv(DATA_PATH)

    missing = [
        col for col in FEATURES_V2
        if col not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Missing required features: {missing}"
        )

    if len(df) <= N_CLUSTERS:
        raise ValueError("Not enough rows to train K-Means.")

    X = df[FEATURES_V2].copy()

    X = X.replace([np.inf, -np.inf], np.nan)

    if X.isna().any().any():
        raise ValueError(
            "Training features contain NaN or infinite values."
        )

    return df, X


def assign_cluster_roles(df, cluster_labels):
    """Assign behavior roles based on cluster-level feature means."""

    result = df.copy()
    result["new_cluster"] = cluster_labels

    cluster_means = (
        result.groupby("new_cluster")[FEATURES_V2]
        .mean()
    )

    # Lowest win rate becomes the support group.
    support_cluster = int(
        cluster_means["win_rate"].idxmin()
    )

    remaining = [
        int(cluster_id)
        for cluster_id in cluster_means.index
        if int(cluster_id) != support_cluster
    ]

    # Higher hint usage becomes hint-heavy.
    remaining = sorted(
        remaining,
        key=lambda cluster_id: (
            -cluster_means.loc[
                cluster_id, "hint_game_rate"
            ],
            cluster_id,
        ),
    )

    heavy_cluster, light_cluster = remaining

    cluster_mapping = {
        support_cluster: "needs_support",
        heavy_cluster: "high_performance_hint_heavy",
        light_cluster: "high_performance_hint_light",
    }

    policy_config = {
        cluster_id: POLICY_TEMPLATES[role].copy()
        for cluster_id, role in cluster_mapping.items()
    }

    return cluster_mapping, policy_config, cluster_means


def main(overwrite=False):
    print("=" * 65)
    print("WORD FLOW PERSONALIZATION V2 TRAINING")
    print("=" * 65)

    if OUTPUT_PATH.exists() and not overwrite:
        raise FileExistsError(
            f"Artifact already exists: {OUTPUT_PATH}\n"
            "Use --overwrite only if you intentionally want to replace it."
        )

    df, X = load_training_data()

    print("\nTraining data:")
    print("Rows:", len(df))
    print("Features:", FEATURES_V2)

    # Fit a new scaler using only the five selected features.
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    # Train K-Means.
    model = KMeans(
        n_clusters=N_CLUSTERS,
        random_state=RANDOM_STATE,
        n_init=20,
    )

    cluster_labels = model.fit_predict(X_scaled)

    # Evaluate clustering separation.
    silhouette = silhouette_score(
        X_scaled,
        cluster_labels,
    )

    # Assign semantic behavior roles.
    cluster_mapping, policy_config, cluster_means = (
        assign_cluster_roles(df, cluster_labels)
    )

    cluster_counts = pd.Series(
        cluster_labels
    ).value_counts().sort_index()

    artifact = {
        "model": model,
        "scaler": scaler,
        "feature_cols": FEATURES_V2,
        "cluster_mapping": cluster_mapping,
        "policy_config": policy_config,
        "version": "2.0.0",
        "training_metadata": {
            "algorithm": "KMeans",
            "n_clusters": N_CLUSTERS,
            "n_rows": len(df),
            "random_state": RANDOM_STATE,
            "silhouette_score": float(silhouette),
            "source": str(DATA_PATH.relative_to(PROJECT_ROOT)),
        },
    }

    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    joblib.dump(artifact, OUTPUT_PATH)

    print("\nCluster distribution:")
    for cluster_id, count in cluster_counts.items():
        print(
            f"Cluster {cluster_id}: {count} windows "
            f"({count / len(df) * 100:.2f}%)"
        )

    print("\nCluster mapping:")
    for cluster_id, role in cluster_mapping.items():
        print(f"{cluster_id}: {role}")

    print("\nPolicy configuration:")
    for cluster_id, policy in policy_config.items():
        print(f"{cluster_id}: {policy}")

    print("\nCluster feature means:")
    print(cluster_means.round(4).to_string())

    print("\nSilhouette Score:", round(silhouette, 4))

    print("\nArtifact saved:")
    print(OUTPUT_PATH)

    print("\nTRAINING COMPLETED SUCCESSFULLY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing an existing V2 artifact.",
    )

    args = parser.parse_args()
    main(overwrite=args.overwrite)

