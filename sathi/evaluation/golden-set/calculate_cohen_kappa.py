#!/usr/bin/env python3
"""Calculate inter-rater Cohen's Kappa from the Role 1 annotation CSV."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


LABELS = (
    "correct_supported",
    "partially_correct",
    "incorrect",
    "unsupported_or_conflicting",
)
DEFAULT_ANNOTATIONS = Path(__file__).resolve().parent / "annotation_template.csv"


def calculate_kappa(
    pairs: list[tuple[str, str]],
) -> tuple[float | None, float, float]:
    count = len(pairs)
    if count == 0:
        return None, 0.0, 0.0
    observed_agreement = sum(left == right for left, right in pairs) / count
    left_counts = Counter(left for left, _ in pairs)
    right_counts = Counter(right for _, right in pairs)
    expected_agreement = sum(
        left_counts[label] * right_counts[label] for label in LABELS
    ) / (count * count)
    if expected_agreement == 1:
        return (1.0 if observed_agreement == 1 else None), observed_agreement, expected_agreement
    kappa = (observed_agreement - expected_agreement) / (1 - expected_agreement)
    return kappa, observed_agreement, expected_agreement


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Calculate Cohen's Kappa for the two independent judge labels."
    )
    parser.add_argument(
        "--annotations",
        type=Path,
        default=DEFAULT_ANNOTATIONS,
        help=f"Completed annotation CSV (default: {DEFAULT_ANNOTATIONS})",
    )
    parser.add_argument(
        "--target",
        type=float,
        default=0.70,
        help="Kappa target from the capstone action plan (default: 0.70).",
    )
    parser.add_argument(
        "--require-all",
        action="store_true",
        help="Fail unless every annotation row has both judge labels.",
    )
    args = parser.parse_args()

    if not args.annotations.is_file():
        raise FileNotFoundError(f"Annotation CSV not found: {args.annotations}")

    pairs: list[tuple[str, str]] = []
    incomplete: list[str] = []
    with args.annotations.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required_columns = {"case_id", "judge_a_label", "judge_b_label"}
        missing_columns = required_columns - set(reader.fieldnames or [])
        if missing_columns:
            raise ValueError(
                "Annotation CSV is missing columns: "
                + ", ".join(sorted(missing_columns))
            )
        for row_number, row in enumerate(reader, start=2):
            case_id = (row.get("case_id") or f"row-{row_number}").strip()
            label_a = (row.get("judge_a_label") or "").strip()
            label_b = (row.get("judge_b_label") or "").strip()
            if not label_a and not label_b:
                incomplete.append(case_id)
                continue
            if not label_a or not label_b:
                incomplete.append(case_id)
                continue
            for judge, label in (("judge_a_label", label_a), ("judge_b_label", label_b)):
                if label not in LABELS:
                    raise ValueError(
                        f"{case_id}: invalid {judge} value {label!r}; "
                        f"choose one of {', '.join(LABELS)}."
                    )
            pairs.append((label_a, label_b))

    if args.require_all and incomplete:
        raise ValueError(
            f"{len(incomplete)} annotation row(s) do not have both labels; "
            "fill every row or omit --require-all to calculate on complete pairs."
        )
    if not pairs:
        raise ValueError("No complete judge-label pairs are available to score.")

    kappa, observed, expected = calculate_kappa(pairs)
    result = {
        "annotations_file": str(args.annotations.resolve()),
        "paired_ratings": len(pairs),
        "incomplete_rows_excluded": len(incomplete),
        "observed_agreement": round(observed, 4),
        "expected_agreement": round(expected, 4),
        "cohen_kappa": round(kappa, 4) if kappa is not None else None,
        "target": args.target,
        "target_met": kappa is not None and kappa >= args.target,
        "labels": list(LABELS),
    }
    print(json.dumps(result, indent=2))
    if kappa is None:
        print(
            "Kappa is undefined because both judges used a single label exclusively.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
