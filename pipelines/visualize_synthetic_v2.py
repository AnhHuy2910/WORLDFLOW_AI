"""
Read-only visualization for WordFlow synthetic-v2 data.

Run from project root:
    python -m pipelines.visualize_synthetic_v2 --output .\reports\synthetic_v2

Reads PostgreSQL only; never inserts or updates records.
Requires matplotlib:
    pip install matplotlib
"""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib.pyplot as plt
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import engine
from backend.models import Player, Game, Guess

VERSION = "synthetic-v2"

def pct(n, total):
    return 100 * n / total if total else 0.0

def main():
    parser = argparse.ArgumentParser(description="Visualize WordFlow synthetic-v2 dataset")
    parser.add_argument("--output", default="reports/synthetic_v2", help="Folder for PNG charts and summary")
    args = parser.parse_args()
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    with Session(engine) as db:
        players = db.scalars(
            select(Player).where(
                Player.experiment_group == "synthetic",
                Player.username.startswith("sim_v2_"),
            )
        ).all()
        player_ids = [p.id for p in players]
        if not player_ids:
            raise SystemExit("No sim_v2_ players found. Run the v2 seed script first.")

        games = db.scalars(
            select(Game).where(
                Game.player_id.in_(player_ids),
                Game.policy_version == VERSION,
            )
        ).all()
        game_ids = [g.id for g in games]
        guesses = db.scalars(select(Guess).where(Guess.game_id.in_(game_ids))).all() if game_ids else []

    if not games:
        raise SystemExit("No synthetic-v2 games found.")

    player_by_id = {p.id: p for p in players}
    guess_counts = Counter()
    guesses_by_game = defaultdict(list)
    for guess in guesses:
        guesses_by_game[guess.game_id].append(guess)
    for g in games:
        guess_counts[len(guesses_by_game[g.id])] += 1

    groups = ["strong", "good", "average", "weak"]
    group_data = {group: Counter() for group in groups}
    difficulty_data = {d: Counter() for d in range(1, 6)}
    status_counts = Counter()
    daily = defaultdict(Counter)
    duration_by_status = defaultdict(list)
    for g in games:
        p = player_by_id[g.player_id]
        group = p.username.split("_")[2] if len(p.username.split("_")) > 2 else "unknown"
        label = "Thắng" if g.status == "won" else "Thua" if g.status == "lost" else g.status
        group_data.setdefault(group, Counter())[label] += 1
        difficulty_data[g.difficulty][label] += 1
        status_counts[label] += 1
        day = g.started_at.date().isoformat()
        daily[day][label] += 1
        if g.started_at and g.ended_at:
            duration_by_status[label].append((g.ended_at - g.started_at).total_seconds() / 60)

    total = len(games)
    wins, losses = status_counts["Thắng"], status_counts["Thua"]
    summary = [
        "WORD FLOW – SYNTHETIC V2 SUMMARY",
        f"Players: {len(players)}",
        f"Games: {total}",
        f"Wins: {wins} ({pct(wins,total):.2f}%)",
        f"Losses: {losses} ({pct(losses,total):.2f}%)",
        f"Win/loss ratio: {wins/max(1,losses):.2f}:1",
        "",
        "By skill group:",
    ]
    for group in groups:
        c = group_data.get(group, Counter())
        n = c["Thắng"] + c["Thua"]
        summary.append(f"{group}: {n} games, win {pct(c['Thắng'],n):.2f}%, loss {pct(c['Thua'],n):.2f}%")
    summary += ["", "By difficulty:"]
    for d in range(1, 6):
        c = difficulty_data[d]
        n = c["Thắng"] + c["Thua"]
        summary.append(f"Difficulty {d}: {n} games, win {pct(c['Thắng'],n):.2f}%, loss {pct(c['Thua'],n):.2f}%")
    (out / "summary.txt").write_text("\n".join(summary), encoding="utf-8")

    # 1. Overall class distribution
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.bar(["Thắng", "Thua"], [wins, losses])
    ax.set_title("Phân phối nhãn thắng / thua – synthetic-v2")
    ax.set_ylabel("Số trận")
    for i, v in enumerate([wins, losses]):
        ax.text(i, v, f"{v} ({pct(v,total):.1f}%)", ha="center", va="bottom")
    fig.tight_layout()
    fig.savefig(out / "01_class_balance.png", dpi=160)
    plt.close(fig)

    # 2. Win rate by player group
    fig, ax = plt.subplots(figsize=(8, 5))
    rates = [pct(group_data[g]["Thắng"], group_data[g]["Thắng"] + group_data[g]["Thua"]) for g in groups]
    ax.bar(groups, rates)
    ax.axhline(50, linestyle="--", linewidth=1, label="50% reference")
    ax.set_ylim(0, 100)
    ax.set_title("Tỷ lệ thắng theo nhóm người chơi")
    ax.set_ylabel("Tỷ lệ thắng (%)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "02_win_rate_by_group.png", dpi=160)
    plt.close(fig)

    # 3. Win rate by difficulty
    fig, ax = plt.subplots(figsize=(8, 5))
    rates = [pct(difficulty_data[d]["Thắng"], difficulty_data[d]["Thắng"] + difficulty_data[d]["Thua"]) for d in range(1, 6)]
    ax.bar([str(d) for d in range(1, 6)], rates)
    ax.set_ylim(0, 100)
    ax.set_title("Tỷ lệ thắng theo độ khó")
    ax.set_xlabel("Độ khó")
    ax.set_ylabel("Tỷ lệ thắng (%)")
    fig.tight_layout()
    fig.savefig(out / "03_win_rate_by_difficulty.png", dpi=160)
    plt.close(fig)

    # 4. Number of guesses
    fig, ax = plt.subplots(figsize=(8, 5))
    x = list(range(1, 7))
    vals = [guess_counts[i] for i in x]
    ax.bar(x, vals)
    ax.set_xticks(x)
    ax.set_title("Phân phối số lượt đoán mỗi trận")
    ax.set_xlabel("Số lượt đoán")
    ax.set_ylabel("Số trận")
    fig.tight_layout()
    fig.savefig(out / "04_guess_count_distribution.png", dpi=160)
    plt.close(fig)

    # 5. Outcomes over time
    days = sorted(daily)
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.plot(days, [daily[d]["Thắng"] for d in days], marker="o", label="Thắng")
    ax.plot(days, [daily[d]["Thua"] for d in days], marker="o", label="Thua")
    ax.set_title("Số trận thắng / thua theo ngày")
    ax.set_xlabel("Ngày")
    ax.set_ylabel("Số trận")
    ax.tick_params(axis="x", rotation=45)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "05_outcomes_over_time.png", dpi=160)
    plt.close(fig)

    # 6. Game duration by outcome
    fig, ax = plt.subplots(figsize=(7, 5))
    labels = [k for k in ["Thắng", "Thua"] if duration_by_status[k]]
    ax.boxplot([duration_by_status[k] for k in labels], tick_labels=labels)
    ax.set_title("Thời lượng trận theo kết quả")
    ax.set_ylabel("Phút")
    fig.tight_layout()
    fig.savefig(out / "06_duration_by_outcome.png", dpi=160)
    plt.close(fig)

    print("\n".join(summary))
    print(f"\nCharts and summary saved to: {out.resolve()}")

if __name__ == "__main__":
    main()
