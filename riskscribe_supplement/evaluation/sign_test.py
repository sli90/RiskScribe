#!/usr/bin/env python
"""Compute the exact two-sided binomial sign test, excluding ties."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def exact_two_sided_p_value(wins: int, losses: int, probability: float) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    observed = (
        math.comb(n, wins)
        * probability**wins
        * (1.0 - probability) ** losses
    )
    total = 0.0
    for candidate_wins in range(n + 1):
        mass = (
            math.comb(n, candidate_wins)
            * probability**candidate_wins
            * (1.0 - probability) ** (n - candidate_wins)
        )
        if mass <= observed + 1e-15:
            total += mass
    return min(1.0, total)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Exact two-sided sign test for system wins versus losses."
    )
    parser.add_argument("--wins", type=int)
    parser.add_argument("--losses", type=int)
    parser.add_argument("--ties", type=int, default=0)
    parser.add_argument(
        "--summary-json",
        type=Path,
        help="Alternative input from referenced_judge.py.",
    )
    parser.add_argument("--null-probability", type=float, default=0.5)
    parser.add_argument("--output", type=Path)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.summary_json:
        source = json.loads(args.summary_json.read_text(encoding="utf-8"))
        wins = int(source["system_wins"])
        losses = int(source["reference_wins"])
        ties = int(source.get("ties", 0))
    else:
        if args.wins is None or args.losses is None:
            raise ValueError("Provide --wins and --losses, or --summary-json.")
        wins = args.wins
        losses = args.losses
        ties = args.ties
    if min(wins, losses, ties) < 0:
        raise ValueError("Counts cannot be negative.")
    if not 0.0 < args.null_probability < 1.0:
        raise ValueError("--null-probability must be between zero and one.")
    result = {
        "schema": "riskscribe_exact_sign_test_v1",
        "system_wins": wins,
        "reference_wins": losses,
        "ties_excluded": ties,
        "non_tie_count": wins + losses,
        "null_win_probability": args.null_probability,
        "alternative": "two-sided",
        "p_value": exact_two_sided_p_value(
            wins,
            losses,
            args.null_probability,
        ),
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
