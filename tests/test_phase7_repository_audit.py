import pandas as pd

from pipelines.phase7_repository_audit import behavioral_summary, quality_summary


def _frame():
    return pd.DataFrame([
        {
            "source": "synthetic", "player_id": "fixture-a", "game_id": "g1",
            "status": "won", "difficulty": 2, "started_at": "2026-01-01T00:00:00Z",
            "ended_at": "2026-01-01T00:03:00Z", "guess_count": 3,
            "hint_count": 1, "duration_ms": 180000, "target_is_win": 1,
            "validation_status": "valid", "validation_errors": 0,
        },
        {
            "source": "synthetic", "player_id": "fixture-a", "game_id": "g2",
            "status": "lost", "difficulty": 3, "started_at": "2026-01-02T00:00:00Z",
            "ended_at": "2026-01-02T00:02:00Z", "guess_count": 6,
            "hint_count": 0, "duration_ms": 120000, "target_is_win": 0,
            "validation_status": "valid", "validation_errors": 0,
        },
    ])


def test_quality_summary_reports_aggregate_only_and_valid_rows():
    result = quality_summary(_frame())
    assert result["total_rows"] == 2
    assert result["valid_rows"] == 2
    assert result["invalid_rows"] == 0
    assert result["unique_players"] == 1
    assert result["unique_games"] == 2
    assert "fixture-a" not in repr(result)


def test_behavioral_summary_separates_abandon_and_uses_completed_win_rate():
    result = behavioral_summary(_frame())
    assert result["source"] == "synthetic"
    assert result["completed_games"] == 2
    assert result["win_rate_completed_games"] == 0.5
    assert result["hint_game_rate"] == 0.5
    assert result["games_per_player"]["mean"] == 2
    assert "fixture-a" not in repr(result)


def test_behavioral_summary_marks_causality_and_retention_unavailable():
    result = behavioral_summary(_frame())
    assert result["retention"].startswith("NOT AVAILABLE")
    assert result["causal_effect"].startswith("NOT ESTIMATED")
