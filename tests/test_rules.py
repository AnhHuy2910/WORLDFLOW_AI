from collections import Counter
from itertools import product

import pytest

from backend.rules import baseline, feedback


@pytest.mark.parametrize("secret,guess,expected", [
    ("apple", "alley", ["green", "yellow", "gray", "yellow", "gray"]),
    ("apple", "allee", ["green", "yellow", "gray", "gray", "green"]),
    ("civic", "vivid", ["gray", "green", "green", "green", "gray"]),
    ("abbey", "babes", ["yellow", "yellow", "green", "green", "gray"]),
    ("apple", "apple", ["green"] * 5),
    ("apple", "crown", ["gray"] * 5),
])
def test_oracles(secret, guess, expected):
    assert feedback(secret, guess) == expected


def test_letter_conservation_exhaustive():
    words = [''.join(chars) for chars in product('ab', repeat=5)]
    for secret in words:
        for guess in words:
            result = feedback(secret, guess)
            for i in range(5):
                assert (result[i] == 'green') == (secret[i] == guess[i])
            allocated = Counter(c for c, color in zip(guess, result) if color != 'gray')
            assert allocated == Counter(secret) & Counter(guess)



def test_baselines():
    assert baseline([], "fixed") == (3, "fixed_level_3")
    assert baseline([], "rule", 2) == (2, "cold_start")

    # Một trận thắng không tăng cấp.
    wins = [
        {"status": "won", "difficulty": 2, "guesses": 2},
        {"status": "won", "difficulty": 2, "guesses": 3},
    ]
    assert baseline(wins, "rule") == (2, "maintain_level")

    # Một trận thua không giảm cấp.
    one_loss = [
        {"status": "lost", "difficulty": 3, "guesses": 6},
        {"status": "won", "difficulty": 3, "guesses": 3},
    ]
    assert baseline(one_loss, "rule") == (3, "maintain_level")

    # Hai trận thua liên tiếp giảm đúng một cấp.
    two_losses = [
        {"status": "lost", "difficulty": 3, "guesses": 6},
        {"status": "lost", "difficulty": 3, "guesses": 6},
    ]
    assert baseline(two_losses, "rule") == (2, "two_losses")

    # Không giảm dưới Level 1.
    level_one_losses = [
        {"status": "lost", "difficulty": 1, "guesses": 6},
        {"status": "lost", "difficulty": 1, "guesses": 6},
    ]
    assert baseline(level_one_losses, "rule") == (
        1,
        "minimum_level_reached",
    )
