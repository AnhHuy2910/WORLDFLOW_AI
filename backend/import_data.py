"""Week 1 dictionary import and streaming, disk-backed source audit; no training."""
import argparse
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import urllib.request

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import AllowedGuess, Solution


EXTRA_SIZE = 1526576711
EXTRA_SHA256 = '0d6727d15c33f8fa842e02c8d5ea1979c417fcb52b4bf4ecb377ee5ff8a5dafc'


def download_extra(path: Path) -> dict:
    """Resume a contiguous raw prefix; bounded parallel range downloads, one file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    current = path.stat().st_size if path.exists() else 0
    if current > EXTRA_SIZE:
        raise ValueError('Local file exceeds verified source size; review it without overwriting')
    chunk = 8 * 1024 * 1024
    url = 'https://huggingface.co/datasets/ExtraJeff/final_homework/resolve/main/wordle_preprocessed.csv'
    def fetch(start: int) -> bytes:
        end = min(start + chunk, EXTRA_SIZE) - 1
        request = urllib.request.Request(url, headers={'Range':f'bytes={start}-{end}'})
        with urllib.request.urlopen(request, timeout=120) as response:
            if response.status != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{EXTRA_SIZE}':
                raise ValueError('Server did not honor the requested byte range')
            data = response.read(end - start + 2)
            if len(data) != end - start + 1:
                raise ValueError('Truncated or oversized range; original prefix is preserved')
            return data
    with path.open('ab') as output, ThreadPoolExecutor(max_workers=8) as pool:
        for group in range(current, EXTRA_SIZE, chunk * 8):
            starts = range(group, min(group + chunk * 8, EXTRA_SIZE), chunk)
            for data in pool.map(fetch, starts):
                output.write(data)
            output.flush()
            print(f'Downloaded {output.tell()}/{EXTRA_SIZE} bytes', flush=True)
    with path.open('rb') as downloaded:
        digest = hashlib.file_digest(downloaded, 'sha256').hexdigest()
    if digest != EXTRA_SHA256:
        raise ValueError('Source checksum mismatch; do not audit/train on this file')
    return {'bytes':EXTRA_SIZE, 'sha256':digest}


def dictionary_rows(path: Path) -> tuple[set[str], list[tuple[str, float | None, int]], dict]:
    allowed: set[str] = set()
    answers: dict[str, float | None] = {}
    invalid = duplicates = rows = 0
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"word", "occurrence", "day"}.issubset(reader.fieldnames or []):
            raise ValueError("Expected word,occurrence,day columns from wordle-words")
        for row in reader:
            rows += 1
            word = row["word"].strip().lower()
            if not re.fullmatch(r"[a-z]{5}", word):
                invalid += 1
                continue
            duplicates += word in allowed
            allowed.add(word)
            frequency = float(row["occurrence"]) if row["occurrence"].strip() else None
            if frequency is not None and (not math.isfinite(frequency) or frequency < 0):
                raise ValueError(f"Invalid frequency at CSV row {rows + 1}")
            if row["day"].strip():
                day = float(row["day"])
                if not math.isfinite(day) or not day.is_integer() or day < 0:
                    raise ValueError(f"Invalid answer day at CSV row {rows + 1}")
                if word in answers and answers[word] != frequency:
                    raise ValueError(f"Conflicting duplicate solution: {word}")
                answers[word] = frequency
    if len(answers) < 5:
        raise ValueError("Need at least five published answers for five heuristic levels")
    ranked = sorted(answers.items(), key=lambda item: (-(item[1] or 0), item[0]))
    solutions = [(word, freq, min(5, 1 + index * 5 // len(ranked)))
                 for index, (word, freq) in enumerate(ranked)]
    return allowed, solutions, {"rows": rows, "invalid_words": invalid, "duplicates": duplicates,
                                "allowed": len(allowed), "solutions": len(solutions),
                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def import_dictionary(path: Path, license_evidence: str, activate_source: bool = False) -> dict:
    if not license_evidence.strip():
        raise ValueError("Provide reviewed license/permission evidence before importing")
    allowed, solutions, summary = dictionary_rows(path)
    # dictionary_rows() is also reused by safe, offline-only tooling. Import
    # the application engine only when the caller explicitly requests a DB import.
    from backend.db import engine

    with Session(engine) as db, db.begin():
        existing_allowed = set(db.scalars(select(AllowedGuess.word)).all())
        existing_solutions = {s.word: s for s in db.scalars(select(Solution)).all()}
        db.add_all(AllowedGuess(word=word) for word in sorted(allowed - existing_allowed))
        for word, frequency, level in solutions:
            current = existing_solutions.get(word)
            if current is None:
                db.add(Solution(word=word, frequency_score=frequency, difficulty=level))
            elif activate_source:
                # Games keep their own difficulty/decision snapshots and solution FK.
                current.frequency_score = frequency
                current.difficulty = level
                current.enabled = True
            elif current.frequency_score != frequency or current.difficulty != level:
                raise ValueError("Dictionary changed; review a versioned update rather than rewriting existing difficulty")
        if activate_source:
            source_answers = {word for word, _, _ in solutions}
            for word, current in existing_solutions.items():
                if word not in source_answers:
                    current.enabled = False
    return {**summary, "license_evidence": license_evidence,
            "difficulty": "Five frequency-rank quantiles, heuristic; missing frequency ranks last"}


def audit_extra(path: Path, sorted_users: bool = False) -> dict:
    """Temporary SQLite is only a disk-backed audit counter, never the app database."""
    with tempfile.TemporaryDirectory(prefix="wordflow-audit-") as directory:
        with closing(sqlite3.connect(str(Path(directory) / "counts.db"))) as counts:
            # Disposable aggregate index only: source CSV remains immutable.
            counts.execute("PRAGMA journal_mode=OFF")
            counts.execute("PRAGMA synchronous=OFF")
            counts.execute("PRAGMA cache_size=-65536")
            counts.execute("CREATE TABLE pairs (username TEXT, game TEXT, n INTEGER, signature TEXT, conflict INTEGER, PRIMARY KEY(username,game)) WITHOUT ROWID")
            rows = invalid_target = invalid_trial = nulls = feedback_bad_rows = canonical_invalid_target = inconsistent_trial = 0
            trial_values: dict[str, int] = {}
            sample_repr = None
            mapping = {}
            null_counts: dict[str, int] = {}
            distribution = {"1": 0, "2–4": 0, "5–9": 0, "10–19": 0, "20+": 0}
            distinct = conflicts = 0
            last_user = -1
            user_pairs: dict[str, tuple[str, bool]] = {}
            def finish_user():
                nonlocal distinct, conflicts
                n = len(user_pairs)
                if n:
                    key = "1" if n == 1 else "2–4" if n < 5 else "5–9" if n < 10 else "10–19" if n < 20 else "20+"
                    distribution[key] += 1
                    distinct += n
                    conflicts += sum(conflict for _, conflict in user_pairs.values())
                    user_pairs.clear()
            with path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                fields = set(reader.fieldnames or [])
                feedback_col = "processed_text" if "processed_text" in fields else "processed"
                if not {"Username", "Game", "Trial", feedback_col, "target"}.issubset(fields):
                    raise ValueError("ExtraJeff CSV schema mismatch")
                mapping = {"Username": "external_player_id", "Game": "external_game_id",
                           "Trial": "trial_raw", feedback_col: "feedback_raw", "target": "target_raw"}
                null_counts = dict.fromkeys(mapping, 0)
                for row in reader:
                    rows += 1
                    row = {column: value or '' for column, value in row.items()}
                    nulls += any(not row[c] for c in mapping)
                    for column in mapping:
                        null_counts[column] += not row[column].strip()
                    invalid_target += not bool(re.fullmatch(r"[a-z]{5}", row["target"]))
                    canonical_invalid_target += not bool(re.fullmatch(r"[a-z]{5}", row["target"].strip().lower()))
                    raw = row["Trial"]
                    trial_values[raw] = trial_values.get(raw, 0) + 1
                    invalid_trial += not bool(re.fullmatch(r"[1-9][0-9]*", raw))
                    sample_repr = sample_repr or repr(row[feedback_col])
                    # Report format only; never infer guess text from colored cells.
                    feedback_raw = row[feedback_col].strip()
                    try:
                        # Only color strings are valid; JSON parsing avoids slow Python ASTs.
                        emoji_rows = json.loads(feedback_raw.replace("'", '"')) if feedback_raw.startswith('[') and len(feedback_raw) < 4096 else feedback_raw.splitlines()
                        valid = isinstance(emoji_rows, list) and 1 <= len(emoji_rows) <= 6 and all(
                            isinstance(line, str) and bool(re.fullmatch("[🟩🟨⬛⬜]{5}", line)) for line in emoji_rows)
                    except ValueError:
                        valid = False
                    feedback_bad_rows += not valid
                    if valid and re.fullmatch(r"[1-6]", raw):
                        inconsistent_trial += len(emoji_rows) != int(raw) or emoji_rows[-1] != '🟩' * 5
                    signature = hashlib.sha256(json.dumps([raw, row['target'], feedback_raw]).encode()).hexdigest()
                    if sorted_users:
                        username = row['Username']
                        if not username.isascii() or not username.isdecimal() or str(int(username)) != username or int(username) < last_user:
                            raise ValueError('Numeric Username ordering failed; rerun without --sorted-users')
                        if int(username) != last_user:
                            finish_user()
                            last_user = int(username)
                        prior = user_pairs.get(row['Game'])
                        user_pairs[row['Game']] = (signature, prior is not None and (prior[0] != signature or prior[1]))
                    else:
                        counts.execute("INSERT INTO pairs VALUES (?,?,1,?,0) ON CONFLICT(username,game) DO UPDATE SET n=n+1, conflict=MAX(conflict, signature != excluded.signature)",
                                       (row["Username"], row["Game"], signature))
                    if rows % 100000 == 0:
                        counts.commit()
                        print(f'Audited {rows} rows', file=sys.stderr, flush=True)
            if sorted_users:
                finish_user()
            else:
                distinct = counts.execute("SELECT COUNT(*) FROM pairs").fetchone()[0]
                conflicts = counts.execute("SELECT COUNT(*) FROM pairs WHERE conflict=1").fetchone()[0]
                for (n,) in counts.execute("SELECT COUNT(*) FROM pairs GROUP BY username"):
                    key = "1" if n == 1 else "2–4" if n < 5 else "5–9" if n < 10 else "10–19" if n < 20 else "20+"
                    distribution[key] += 1
            return {"rows": rows, "distinct_user_game": distinct, "duplicate_rate": (rows-distinct)/rows if rows else None,
                    "games_per_user": distribution, "rows_with_nulls": nulls, "trial_values": trial_values,
                    "nulls_by_column": null_counts,
                    "invalid_trial": invalid_trial, "invalid_targets": invalid_target,
                    "invalid_targets_after_lowercase": canonical_invalid_target,
                    "conflicting_user_game_pairs": conflicts,
                    "trial_feedback_inconsistencies": inconsistent_trial,
                    "feedback_format_flags": feedback_bad_rows, "sample_feedback_repr": sample_repr,
                    "mapping": mapping, "game_order": "UNVERIFIED; Game is an ID, not proven chronological",
                    "decision": "CONDITIONAL: provenance, license, duplicate conflicts and chronology require review"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["dictionary", "extra-audit", "dictionary-audit", "extra-download"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--license-evidence", default="")
    parser.add_argument("--activate-source", action="store_true", help="Use this answer pool for future games, preserving historical games and dictionary rows")
    parser.add_argument("--sorted-users", action="store_true", help="Verify numeric Username order and use bounded per-user counts")
    args = parser.parse_args()
    if args.kind == "extra-download":
        result = download_extra(args.path)
    elif args.kind == "extra-audit":
        result = audit_extra(args.path, sorted_users=args.sorted_users)
    elif args.kind == "dictionary-audit":
        result = dictionary_rows(args.path)[2]
    else:
        result = import_dictionary(args.path, args.license_evidence, activate_source=args.activate_source)
    # ASCII escapes preserve Unicode data and work with Windows legacy consoles.
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
