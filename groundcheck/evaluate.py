"""Measure the checker against hand-labelled claims.

    python3 -m groundcheck.evaluate

Reads eval/labelled.jsonl - one claim per line, with the verdict a careful
human reader would give it - and reports how often the checker agrees.

The labels were written by reading the policy, not by running the checker and
writing down what it said. That distinction is the whole point: if you label
from the output you measure nothing.

Two baselines run alongside, because an accuracy number on its own means
nothing:

  always-supported   what you get by never looking at the document
  overlap-only       word overlap with the number, polarity and
                     mentioned-elsewhere checks switched off

If the real checker does not clearly beat both, the extra machinery is
decoration and should be deleted.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List

from .checker import (
    CONTRADICTED,
    NOT_SUPPORTED,
    PARTIAL,
    SUPPORTED,
    Config,
    check,
)

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
VERDICTS = [SUPPORTED, PARTIAL, NOT_SUPPORTED, CONTRADICTED]

DOCUMENTS = {
    "returns": EXAMPLES_DIR / "returns_policy.md",
    "leave": EVAL_DIR / "leave_policy.md",
}


def load_labelled(path: Path | None = None) -> List[dict]:
    path = path or (EVAL_DIR / "labelled.jsonl")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def predict(rows: List[dict], config: Config) -> List[str]:
    docs = {name: p.read_text(encoding="utf-8") for name, p in DOCUMENTS.items()}
    out = []
    for row in rows:
        claims = check(docs[row["doc"]], row["claim"], config=config)["claims"]
        out.append(claims[0]["verdict"] if claims else NOT_SUPPORTED)
    return out


def accuracy(gold: List[str], pred: List[str]) -> float:
    if not gold:
        return 0.0
    return sum(g == p for g, p in zip(gold, pred)) / len(gold)


def per_class(gold: List[str], pred: List[str]) -> Dict[str, Dict[str, float]]:
    stats = {}
    for verdict in VERDICTS:
        tp = sum(g == verdict and p == verdict for g, p in zip(gold, pred))
        fp = sum(g != verdict and p == verdict for g, p in zip(gold, pred))
        fn = sum(g == verdict and p != verdict for g, p in zip(gold, pred))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        stats[verdict] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": tp + fn,
        }
    return stats


def confusion(gold: List[str], pred: List[str]) -> Dict[str, Counter]:
    matrix: Dict[str, Counter] = {v: Counter() for v in VERDICTS}
    for g, p in zip(gold, pred):
        matrix[g][p] += 1
    return matrix


def _bar(title: str) -> str:
    return f"\n{title}\n{'-' * len(title)}"


def report(path: Path | None = None) -> float:
    rows = load_labelled(path)
    gold = [r["gold"] for r in rows]
    pred = predict(rows, Config())

    print(f"{len(rows)} hand-labelled claims over {len(DOCUMENTS)} documents")

    print(_bar("confusion matrix (rows = correct answer, columns = checker)"))
    header = " " * 16 + "".join(f"{v[:9]:>11}" for v in VERDICTS)
    print(header)
    matrix = confusion(gold, pred)
    for verdict in VERDICTS:
        row = "".join(f"{matrix[verdict][p]:>11}" for p in VERDICTS)
        print(f"{verdict:<16}{row}")

    print(_bar("per verdict"))
    print(f"{'':<16}{'precision':>11}{'recall':>11}{'f1':>11}{'n':>6}")
    stats = per_class(gold, pred)
    for verdict in VERDICTS:
        s = stats[verdict]
        print(
            f"{verdict:<16}{s['precision']:>11.2f}{s['recall']:>11.2f}"
            f"{s['f1']:>11.2f}{s['support']:>6}"
        )

    print(_bar("accuracy by trap"))
    by_trap: Dict[str, List[bool]] = defaultdict(list)
    for row, p in zip(rows, pred):
        by_trap[row.get("trap", "plain")].append(row["gold"] == p)
    for trap in sorted(by_trap, key=lambda t: sum(by_trap[t]) / len(by_trap[t])):
        hits = by_trap[trap]
        print(f"{trap:<16}{sum(hits) / len(hits):>11.2f}{'':>11}{'':>11}{len(hits):>6}")

    print(_bar("against the baselines"))
    overall = accuracy(gold, pred)
    baselines = {
        "always-supported": [SUPPORTED] * len(rows),
        "overlap-only": predict(
            rows,
            Config(
                use_number_check=False,
                use_polarity_check=False,
                use_elsewhere_check=False,
            ),
        ),
    }
    for name, baseline_pred in baselines.items():
        print(f"{name:<22}{accuracy(gold, baseline_pred):.2f}")
    print(f"{'this checker':<22}{overall:.2f}")

    print(_bar("every claim it got wrong"))
    wrong = [(r, p) for r, p in zip(rows, pred) if r["gold"] != p]
    if not wrong:
        print("none")
    for row, p in wrong:
        print(f"  gold {row['gold']:<14} got {p:<14} [{row.get('trap', '')}] {row['claim']}")

    return overall


def _main() -> int:
    # Without this, piping into `head` or `less` and quitting early prints a
    # BrokenPipeError traceback over the output you were reading.
    import os
    import sys

    try:
        report()
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
