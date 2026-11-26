
from pathlib import Path
import joblib
import pandas as pd
from statistics import mean
from threading import Lock

from sqlalchemy import select
from backend.models import Game, Guess, Hint
from backend.services.real_personalization import (
    KMEANS_FEATURES,
    aggregate_kmeans_features,
)

# Project root: thư mục chứa backend/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

ARTIFACT_PATH = (
    PROJECT_ROOT
    / "artifacts"
    / "wordflow_personalization_v2.joblib"
)


class PersonalizationService:
    """Predict player behavior and return personalization policies."""

    def __init__(self, artifact_path=ARTIFACT_PATH):
        artifact_path = Path(artifact_path)

        if not artifact_path.exists():
            raise FileNotFoundError(
                f"Personalization artifact not found: {artifact_path}"
            )

        artifact = joblib.load(artifact_path)

        self.model = artifact["model"]
        self.scaler = artifact["scaler"]
        self.feature_cols = artifact["feature_cols"]
        self.cluster_mapping = artifact["cluster_mapping"]
        self.policy_config = artifact["policy_config"]
        self.version = artifact["version"]

        if tuple(self.feature_cols) != KMEANS_FEATURES:
            raise ValueError("KMeans V2 artifact feature contract is incompatible.")

        self.model_version = f"wordflow-personalization-{self.version}"

    def predict(self, features: dict) -> dict:
        """Predict behavior cluster and its personalization policy."""

        missing = [
            col for col in self.feature_cols
            if col not in features
        ]

        if missing:
            raise ValueError(
                f"Missing required features: {missing}"
            )

        row = pd.DataFrame(
            [[features[col] for col in self.feature_cols]],
            columns=self.feature_cols
        )

        if row.isna().any().any():
            raise ValueError("Features must not contain missing values.")

        if not all(
            pd.api.types.is_numeric_dtype(row[col])
            for col in self.feature_cols
        ):
            raise ValueError("All features must be numeric.")

        if not all(
            pd.notna(row[col].iloc[0])
            for col in self.feature_cols
        ):
            raise ValueError("Features must be finite numbers.")

        if not all(
            float(value) == float(value)
            and abs(float(value)) != float("inf")
            for value in row.iloc[0]
        ):
            raise ValueError("Features must be finite numbers.")

        scaled = self.scaler.transform(row)
        cluster = int(self.model.predict(scaled)[0])

        behavior = self.cluster_mapping[cluster]
        policy = self.policy_config[cluster]

        current_difficulty = int(
            round(float(features["avg_difficulty"]))
        )
        current_difficulty = max(
            1, min(5, current_difficulty)
        )

        recommended_difficulty = max(
            1,
            min(
                5,
                current_difficulty
                + int(policy["difficulty_change"])
            )
        )

        return {
            "cluster": cluster,
            "behavior_role": behavior,
            "policy": policy["policy"],
            "hint_strategy": policy["hint_strategy"],
            "current_difficulty": current_difficulty,
            "recommended_difficulty": recommended_difficulty,
            "difficulty_change": (
                recommended_difficulty - current_difficulty
            ),
            "model_version": self.model_version,
        }



    def build_feature_windows(self, db, player_id, window_size=10):
        """Build non-overlapping behavioral windows."""

        games = db.execute(
            # Keep the feature reader compatible with pre-Journey databases:
            # journey_id is intentionally not part of feature engineering.
            select(
                Game.id,
                Game.player_id,
                Game.solution_id,
                Game.difficulty,
                Game.status,
                Game.started_at,
                Game.ended_at,
                Game.decision_json,
            )
            .where(
                Game.player_id == player_id,
                Game.status.in_(["won", "lost"]),
                Game.decision_json["simulator_version"].as_string() == "synthetic-v2.1"
            )
            .order_by(Game.started_at, Game.id)
        ).all()

        if len(games) < window_size:
            return []

        windows = []

        for start in range(
            0, len(games) - window_size + 1, window_size
        ):
            window = games[start:start + window_size]

            guess_counts = []
            hint_counts = []
            guess_times = []

            for game in window:
                guesses = db.scalars(
                    select(Guess).where(
                        Guess.game_id == game.id
                    )
                ).all()

                hints = db.scalars(
                    select(Hint).where(
                        Hint.game_id == game.id
                    )
                ).all()

                guess_counts.append(len(guesses))
                hint_counts.append(len(hints))

                elapsed_values = [
                    float(g.elapsed_ms)
                    for g in guesses
                    if g.elapsed_ms is not None
                ]

                if elapsed_values:
                    guess_times.append(mean(elapsed_values))

            difficulties = [
                float(game.difficulty) for game in window
            ]

            features = aggregate_kmeans_features(
                [game.status for game in window],
                guess_counts,
                guess_times,
                hint_counts,
                difficulties,
            )

            windows.append({
                "window_start": start + 1,
                "window_end": start + window_size,
                "features": features
            })

        return windows

    
    def predict_stable_cluster(self, windows):
        """
        Predict cluster for each window and smooth using
        two consecutive windows to confirm a cluster change.
        """

        if not windows:
            return None

        current_cluster = None
        previous_cluster = None
        results = []

        for window in windows:
            features = window["features"]

            prediction = self.predict(features)
            cluster = prediction["cluster"]

            if current_cluster is None:
                current_cluster = cluster

            elif cluster == previous_cluster:
                current_cluster = cluster

            previous_cluster = cluster

            results.append({
                "window_start": window["window_start"],
                "window_end": window["window_end"],
                "cluster": cluster,
                "stable_cluster": current_cluster,
                "features": features
            })

        latest = results[-1]
        stable_cluster = latest["stable_cluster"]

        role = self.cluster_mapping[stable_cluster]
        policy = self.policy_config[stable_cluster]

        return {
            "cluster": latest["cluster"],
            "stable_cluster": stable_cluster,
            "behavior_role": role,
            "policy": policy["policy"],
            "hint_strategy": policy["hint_strategy"],
            "features": latest["features"],
            "window_start": latest["window_start"],
            "window_end": latest["window_end"],
            "model_version": self.model_version
        }

class _LazyPersonalizationService:
    """Load the artifact on first actual service use, then reuse one instance."""

    _DEFERRED_METHODS = frozenset({
        "predict",
        "build_feature_windows",
        "predict_stable_cluster",
    })

    def __init__(self, factory=PersonalizationService):
        self._factory = factory
        self._instance = None
        self._lock = Lock()

    def _get_instance(self):
        if self._instance is None:
            with self._lock:
                if self._instance is None:
                    # Let missing/corrupt artifact and dependency errors surface
                    # when personalization is actually requested.
                    self._instance = self._factory()
        return self._instance

    def __getattr__(self, name):
        if name in self._DEFERRED_METHODS:
            def invoke(*args, **kwargs):
                return getattr(self._get_instance(), name)(*args, **kwargs)
            return invoke
        return getattr(self._get_instance(), name)


# Importing the API does not load the model artifact. The first personalization
# method/property access loads it once and subsequent calls reuse that instance.
personalization_service = _LazyPersonalizationService()
