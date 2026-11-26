from collections import Counter


def feedback(secret: str, guess: str) -> list[str]:
    """Consume exact matches before allocating remaining letters left to right."""
    result = ["gray"] * 5
    remaining = Counter(secret)
    for i, letter in enumerate(guess):
        if secret[i] == letter:
            result[i] = "green"
            remaining[letter] -= 1
    for i, letter in enumerate(guess):
        if result[i] != "green" and remaining[letter] > 0:
            result[i] = "yellow"
            remaining[letter] -= 1
    return result



def baseline(history: list[dict], policy: str, cold_start: int = 3) -> tuple[int, str]:
    if policy == "fixed":
        return 3, "fixed_level_3"

    if not history:
        return cold_start, "cold_start"

    # Lấy cấp độ của trận gần nhất.
    level = history[0]["difficulty"]

    # Chỉ giảm một cấp khi hai trận gần nhất đều thua.
    if (
        len(history) >= 2
        and history[0]["status"] == "lost"
        and history[1]["status"] == "lost"
    ):
        if level > 1:
            return level - 1, "two_losses"

        return 1, "minimum_level_reached"

    # Thắng hoặc chỉ thua một trận: giữ nguyên cấp độ.
    return level, "maintain_level"
