
from pathlib import Path
from uuid import uuid4

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import engine
from backend.models import Player
from backend.services.personalization import personalization_service


def evaluate_all_players():
    window_rows = []
    player_rows = []
    player_keys = {}

    with Session(engine) as db:
        players = db.scalars(
            select(Player)
            .where(Player.experiment_group == "synthetic")
            .order_by(Player.username)
        ).all()

        print("Tổng tài khoản synthetic:", len(players))

        for index, player in enumerate(players, start=1):
            windows = personalization_service.build_feature_windows(
                db, player.id, window_size=10
            )

            if not windows:
                continue

            player_key = player_keys.get(player.username)
            if player_key is None:
                player_key = uuid4().hex
                player_keys[player.username] = player_key

            current_cluster = None
            previous_cluster = None
            predictions = []

            for window in windows:
                features = window["features"]

                prediction = personalization_service.predict(features)
                raw_cluster = prediction["cluster"]

                # Smoothing: confirm a change with two consecutive windows.
                if current_cluster is None:
                    current_cluster = raw_cluster
                elif raw_cluster == previous_cluster:
                    current_cluster = raw_cluster

                previous_cluster = raw_cluster
                stable_cluster = current_cluster

                policy = personalization_service.policy_config[
                    stable_cluster
                ]

                row = {
                    "player_key": player_key,
                    "window_start": window["window_start"],
                    "window_end": window["window_end"],
                    "cluster": raw_cluster,
                    "stable_cluster": stable_cluster,
                    "behavior_role":
                        personalization_service.cluster_mapping[
                            stable_cluster
                        ],
                    "policy": policy["policy"],
                    "hint_strategy": policy["hint_strategy"],
                    "difficulty_change":
                        policy["difficulty_change"],
                    **features
                }

                predictions.append(row)
                window_rows.append(row)

            latest = predictions[-1]

            current_difficulty = max(
                1,
                min(5, round(latest["avg_difficulty"]))
            )

            recommended_difficulty = max(
                1,
                min(
                    5,
                    current_difficulty
                    + int(latest["difficulty_change"])
                )
            )

            stability = sum(
                predictions[i]["cluster"]
                == predictions[i - 1]["cluster"]
                for i in range(1, len(predictions))
            )

            stability_rate = (
                stability / (len(predictions) - 1)
                if len(predictions) > 1
                else 1.0
            )

            player_rows.append({
                "player_key": player_key,
                "num_windows": len(predictions),
                "latest_cluster": latest["cluster"],
                "stable_cluster": latest["stable_cluster"],
                "behavior_role": latest["behavior_role"],
                "policy": latest["policy"],
                "hint_strategy": latest["hint_strategy"],
                "current_difficulty": current_difficulty,
                "recommended_difficulty": recommended_difficulty,
                "difficulty_change": latest["difficulty_change"],
                "stability_rate": stability_rate,
                "win_rate": latest["win_rate"],
                "avg_guesses": latest["avg_guesses"],
                "hint_game_rate": latest["hint_game_rate"],
                "avg_guess_time_ms": latest["avg_guess_time_ms"],
            })

            if index % 10 == 0:
                print(f"Đã xử lý {index}/{len(players)} tài khoản")

    if not player_rows:
        print("Không có tài khoản nào đủ dữ liệu.")
        return

    df_windows = pd.DataFrame(window_rows)
    df_players = pd.DataFrame(player_rows)

    output_dir = Path("artifacts/personalization_evaluation")
    output_dir.mkdir(parents=True, exist_ok=True)

    df_windows.to_csv(
        output_dir / "window_predictions.csv",
        index=False
    )

    df_players.to_csv(
        output_dir / "player_predictions.csv",
        index=False
    )

    print("\n========== KẾT QUẢ ĐÁNH GIÁ ==========")

    print("\nSố tài khoản được đánh giá:", len(df_players))
    print("Tổng số cửa sổ:", len(df_windows))

    print("\n--- Phân bố cluster theo tài khoản ---")
    print(
        df_players["stable_cluster"]
        .value_counts()
        .sort_index()
    )

    print("\n--- Phân bố vai trò hành vi ---")
    print(df_players["behavior_role"].value_counts())

    print("\n--- Phân bố chính sách ---")
    print(df_players["policy"].value_counts())

    print("\n--- Đặc trưng trung bình theo cluster ---")
    print(
        df_windows.groupby("stable_cluster")[
            [
                "win_rate",
                "avg_guesses",
                "guess_variability",
                "avg_guess_time_ms",
                "hint_game_rate",
                "avg_difficulty",
                "difficulty_variability",
            ]
        ].mean().round(4)
    )

    print("\n--- Độ ổn định trung bình ---")
    print(
        round(df_players["stability_rate"].mean(), 4)
    )

    print("\n--- Đề xuất độ khó ---")
    print(
        df_players[
            [
                "current_difficulty",
                "recommended_difficulty"
            ]
        ].value_counts().sort_index()
    )

    print("\nĐã lưu kết quả tại:", output_dir.resolve())


if __name__ == "__main__":
    evaluate_all_players()
