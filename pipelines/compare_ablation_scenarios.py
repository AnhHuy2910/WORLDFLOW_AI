
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]

INPUT_DIR = (
    ROOT
    / "artifacts"
    / "personalization_ablation"
)

OUTPUT_DIR = INPUT_DIR / "scenario_comparison"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


EXPERIMENTS = [
    "A_7_features",
    "B_5_features",
    "C_4_features",
]

ROLE_ORDER = [
    "needs_support",
    "high_performance_hint_heavy",
    "high_performance_hint_light",
]

SCENARIO_ORDER = [
    "weak",
    "average",
    "good",
    "strong",
]


def extract_scenario(username):
    parts = str(username).split("_")

    if len(parts) < 4 or parts[0] != "sim" or parts[1] != "v2":
        return "unknown"

    return parts[2]


all_results = []

for experiment in EXPERIMENTS:

    path = INPUT_DIR / f"{experiment}_predictions.csv"

    if not path.exists():
        raise FileNotFoundError(path)

    df = pd.read_csv(path)

    required = [
        "username",
        "window_end",
        "behavior_role",
    ]

    missing = [c for c in required if c not in df.columns]

    if missing:
        raise ValueError(f"{experiment} thiếu cột: {missing}")

    df["scenario"] = df["username"].apply(extract_scenario)

    # Chỉ lấy cửa sổ mới nhất của mỗi tài khoản
    latest = (
        df.sort_values(["username", "window_end"])
        .groupby("username", as_index=False)
        .tail(1)
        .copy()
    )

    print("\n" + "=" * 65)
    print(experiment)
    print("=" * 65)

    print("Số tài khoản:", latest["username"].nunique())
    print("\nPhân bố kịch bản:")
    print(latest["scenario"].value_counts())

    # Bảng số lượng tài khoản
    count_table = pd.crosstab(
        latest["scenario"],
        latest["behavior_role"],
    ).reindex(
        index=SCENARIO_ORDER,
        columns=ROLE_ORDER,
        fill_value=0,
    )

    # Bảng tỷ lệ theo từng kịch bản
    percent_table = (
        count_table
        .div(count_table.sum(axis=1).replace(0, pd.NA), axis=0)
        .mul(100)
        .fillna(0)
    )

    print("\nSố tài khoản theo kịch bản:")
    print(count_table.to_string())

    print("\nTỷ lệ phần trăm theo từng kịch bản (%):")
    print(percent_table.round(2).to_string())

    count_table.to_csv(
        OUTPUT_DIR / f"{experiment}_scenario_counts.csv",
        encoding="utf-8-sig",
    )

    percent_table.to_csv(
        OUTPUT_DIR / f"{experiment}_scenario_percentages.csv",
        encoding="utf-8-sig",
    )

    # Lưu dữ liệu tài khoản mới nhất
    latest["experiment"] = experiment
    all_results.append(latest)


# Gộp kết quả A/B/C
combined = pd.concat(all_results, ignore_index=True)

combined.to_csv(
    OUTPUT_DIR / "all_experiments_latest_players.csv",
    index=False,
    encoding="utf-8-sig",
)

print("\nĐã lưu kết quả tại:")
print(OUTPUT_DIR)
