
"""Compare K-Means personalization feature sets (A/B/C).

A: Original 7 features.
B: Remove avg_difficulty and difficulty_variability.
C: Keep 4 core behavioral features.

Input:
    artifacts/personalization_evaluation/window_predictions.csv

Output:
    artifacts/personalization_ablation/
"""

from pathlib import Path

import pandas as pd
import numpy as np

from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import silhouette_score


PROJECT_ROOT = Path(__file__).resolve().parents[1]

INPUT_PATH = (
    PROJECT_ROOT
    / "artifacts"
    / "personalization_evaluation"
    / "window_predictions.csv"
)

OUTPUT_DIR = (
    PROJECT_ROOT
    / "artifacts"
    / "personalization_ablation"
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# 1. Feature configurations
# --------------------------------------------------

FEATURE_SETS = {
    "A_7_features": [
        "win_rate",
        "avg_guesses",
        "guess_variability",
        "avg_guess_time_ms",
        "hint_game_rate",
        "avg_difficulty",
        "difficulty_variability",
    ],

    "B_5_features": [
        "win_rate",
        "avg_guesses",
        "guess_variability",
        "avg_guess_time_ms",
        "hint_game_rate",
    ],

    "C_4_features": [
        "win_rate",
        "avg_guesses",
        "avg_guess_time_ms",
        "hint_game_rate",
    ],
}


# --------------------------------------------------
# 2. Load data
# --------------------------------------------------

if not INPUT_PATH.exists():
    raise FileNotFoundError(
        f"Không tìm thấy dữ liệu: {INPUT_PATH}"
    )

df = pd.read_csv(INPUT_PATH)

if "player_key" not in df.columns:
    raise ValueError(
        "CSV thiếu cột bắt buộc 'player_key' để tính cluster stability."
    )

print("========== INPUT DATA ==========")
print("Rows:", len(df))
print("Columns:", df.columns.tolist())

required_columns = [
    "player_key",
    "window_start",
    *FEATURE_SETS["A_7_features"],
]

missing = [
    col for col in required_columns
    if col not in df.columns
]

if missing:
    raise ValueError(
        f"Thiếu các cột cần thiết: {missing}"
    )

df = df.copy()

# Ensure numeric features
for feature in FEATURE_SETS["A_7_features"]:
    df[feature] = pd.to_numeric(
        df[feature], errors="coerce"
    )

df = df.replace([np.inf, -np.inf], np.nan)

df = df.dropna(
    subset=FEATURE_SETS["A_7_features"]
).copy()

if len(df) < 4:
    raise ValueError("Không đủ dữ liệu để chạy K-Means.")

print("Rows after cleaning:", len(df))


# --------------------------------------------------
# 3. Assign behavior roles from cluster centers
# --------------------------------------------------

def assign_roles(centers_df):
    """
    Identify:
    - needs_support: weakest performance cluster
    - remaining clusters: compare hint usage
    """

    support_cluster = sorted(
        centers_df.index,
        key=lambda cluster: (
            centers_df.loc[cluster, "win_rate"],
            -centers_df.loc[cluster, "avg_guesses"],
            -centers_df.loc[cluster, "avg_guess_time_ms"],
        )
    )[0]

    remaining = [
        cluster for cluster in centers_df.index
        if cluster != support_cluster
    ]

    heavy_cluster = max(
        remaining,
        key=lambda cluster:
            centers_df.loc[cluster, "hint_game_rate"]
    )

    light_cluster = next(
        cluster for cluster in remaining
        if cluster != heavy_cluster
    )

    return {
        support_cluster: "needs_support",
        heavy_cluster: "high_performance_hint_heavy",
        light_cluster: "high_performance_hint_light",
    }


# --------------------------------------------------
# 4. Run A/B/C experiments
# --------------------------------------------------

summary_rows = []
all_predictions = []
all_role_means = []

for experiment_name, features in FEATURE_SETS.items():

    print("\n" + "=" * 55)
    print("EXPERIMENT:", experiment_name)
    print("=" * 55)

    X = df[features].astype(float)

    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    model = KMeans(
        n_clusters=3,
        random_state=42,
        n_init=20,
    )

    labels = model.fit_predict(X_scaled)

    silhouette = silhouette_score(
        X_scaled,
        labels
    )

    # Cluster centers in original feature scale
    centers = pd.DataFrame(
        scaler.inverse_transform(model.cluster_centers_),
        columns=features,
    )

    # Fill missing features for consistent role assignment
    for feature in FEATURE_SETS["A_7_features"]:
        if feature not in centers.columns:
            centers[feature] = np.nan

    # Role assignment uses performance and hint behavior.
    # These features exist in all three configurations.
    role_mapping = assign_roles(centers)

    result = df.copy()

    result["experiment"] = experiment_name
    result["cluster"] = labels
    result["behavior_role"] = [
        role_mapping[label] for label in labels
    ]

    # Cluster distribution
    counts = pd.Series(labels).value_counts().sort_index()

    print("Silhouette:", round(silhouette, 4))
    print("Cluster distribution:")

    for cluster, count in counts.items():
        print(
            f"  Cluster {cluster}: "
            f"{count} windows "
            f"({count / len(result):.1%})"
        )

    print("Role mapping:", role_mapping)

    # --------------------------------------------------
    # Stability: same player, adjacent windows
    # --------------------------------------------------

    ordered = result.sort_values(
        ["player_key", "window_start"]
    )

    same_player = (
        ordered["player_key"]
        == ordered["player_key"].shift(1)
    )

    same_cluster = (
        ordered["cluster"]
        == ordered["cluster"].shift(1)
    )

    valid_transitions = same_player.sum()

    stability = (
        (same_cluster & same_player).sum()
        / valid_transitions
        if valid_transitions > 0
        else np.nan
    )

    print(
        "Adjacent-window stability:",
        round(stability, 4)
        if pd.notna(stability)
        else "N/A"
    )

    # Role-level feature means
    role_means = (
        result.groupby("behavior_role")[
            FEATURE_SETS["A_7_features"]
        ]
        .mean()
        .reset_index()
    )

    role_means.insert(
        0, "experiment", experiment_name
    )

    all_role_means.append(role_means)

    # Save predictions
    prediction_path = (
        OUTPUT_DIR
        / f"{experiment_name}_predictions.csv"
    )

    result.to_csv(
        prediction_path,
        index=False,
        encoding="utf-8-sig",
    )

    all_predictions.append(result)

    summary_rows.append({
        "experiment": experiment_name,
        "features": len(features),
        "silhouette": silhouette,
        "stability": stability,
        "cluster_0_count": int(counts.get(0, 0)),
        "cluster_1_count": int(counts.get(1, 0)),
        "cluster_2_count": int(counts.get(2, 0)),
        "support_count": int(
            (result["behavior_role"] == "needs_support").sum()
        ),
        "hint_heavy_count": int(
            (
                result["behavior_role"]
                == "high_performance_hint_heavy"
            ).sum()
        ),
        "hint_light_count": int(
            (
                result["behavior_role"]
                == "high_performance_hint_light"
            ).sum()
        ),
    })


# --------------------------------------------------
# 5. Export comparison
# --------------------------------------------------

summary = pd.DataFrame(summary_rows)

role_comparison = pd.concat(
    all_role_means,
    ignore_index=True
)

summary_path = OUTPUT_DIR / "ablation_summary.csv"
role_path = OUTPUT_DIR / "ablation_role_means.csv"

summary.to_csv(
    summary_path,
    index=False,
    encoding="utf-8-sig",
)

role_comparison.to_csv(
    role_path,
    index=False,
    encoding="utf-8-sig",
)


# --------------------------------------------------
# 6. Display results
# --------------------------------------------------

print("\n" + "=" * 65)
print("FINAL A/B/C COMPARISON")
print("=" * 65)

print(
    summary.round(4).to_string(index=False)
)

print("\n========== ROLE FEATURE MEANS ==========")

print(
    role_comparison.round(4).to_string(index=False)
)

print("\n========== OUTPUT FILES ==========")
print("Summary:", summary_path)
print("Role means:", role_path)
print("Output directory:", OUTPUT_DIR)
