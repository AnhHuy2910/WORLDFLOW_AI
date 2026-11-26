"""Offline contract checks for the existing KMeans V2 Hint policy."""

import pytest

from backend.services.personalization import PersonalizationService


@pytest.fixture(scope="module")
def service():
    return PersonalizationService()


def _features(**overrides):
    values = {
        "win_rate": 0.9,
        "avg_guesses": 3.2,
        "guess_variability": 1.1,
        "avg_guess_time_ms": 150_000,
        "hint_game_rate": 0.2,
        "avg_difficulty": 3,
    }
    values.update(overrides)
    return values


def test_all_kmeans_clusters_have_supported_hint_strategies(service):
    assert set(service.cluster_mapping) == {0, 1, 2}
    assert set(service.policy_config) == {0, 1, 2}
    assert {
        policy["hint_strategy"] for policy in service.policy_config.values()
    } <= {
        "proactive_optional_hint",
        "keep_hint_available",
        "do_not_push_hint",
    }


@pytest.mark.parametrize(
    ("features", "expected_cluster", "expected_strategy"),
    [
        (
            _features(
                win_rate=0.98,
                avg_guesses=2.1,
                guess_variability=0.35,
                avg_guess_time_ms=125_000,
                hint_game_rate=0.05,
            ),
            0,
            "do_not_push_hint",
        ),
        (
            _features(
                win_rate=0.55,
                avg_guesses=4.8,
                guess_variability=1.8,
                avg_guess_time_ms=210_000,
                hint_game_rate=0.10,
            ),
            1,
            "proactive_optional_hint",
        ),
    ],
)
def test_synthetic_feature_vectors_map_to_current_policy(
    service, features, expected_cluster, expected_strategy
):
    prediction = service.predict(features)
    assert prediction["cluster"] == expected_cluster
    assert prediction["hint_strategy"] == expected_strategy


def test_empty_history_has_no_prediction(service):
    assert service.predict_stable_cluster([]) is None


@pytest.mark.parametrize(
    "features",
    [
        {"win_rate": 1.0},
        _features(hint_game_rate=float("nan")),
        _features(avg_guesses=float("inf")),
    ],
)
def test_invalid_features_are_rejected(service, features):
    with pytest.raises(ValueError):
        service.predict(features)


def test_inference_exception_propagates_to_caller_fallback_boundary(service):
    class BrokenModel:
        def predict(self, _scaled):
            raise RuntimeError("synthetic inference failure")

    original = service.model
    service.model = BrokenModel()
    try:
        with pytest.raises(RuntimeError, match="synthetic inference failure"):
            service.predict(_features())
    finally:
        service.model = original


def test_unknown_model_cluster_cannot_select_a_policy(service):
    class UnknownClusterModel:
        def predict(self, _scaled):
            return [999]

    original = service.model
    service.model = UnknownClusterModel()
    try:
        with pytest.raises(KeyError):
            service.predict(_features())
    finally:
        service.model = original
