import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List


DEFAULT_INPUT = "02_users/candidate_users.csv"
DEFAULT_OUT_SCORED = "02_users/candidate_users_scored.csv"
DEFAULT_OUT_CORE_V1 = "02_users/core_users_v1.csv"
DEFAULT_OUT_CORE_V2 = "02_users/core_users_v2.csv"
DEFAULT_OUT_SUMMARY = "04_outputs/diagnostics/core_user_summary.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score candidate users and derive core-user versions."
    )
    parser.add_argument(
        "--input",
        default=DEFAULT_INPUT,
        help="Candidate users CSV input path.",
    )
    parser.add_argument(
        "--out-scored",
        default=DEFAULT_OUT_SCORED,
        help="Scored candidate users CSV output path.",
    )
    parser.add_argument(
        "--out-core-v1",
        default=DEFAULT_OUT_CORE_V1,
        help="Core users version 1 CSV output path.",
    )
    parser.add_argument(
        "--out-core-v2",
        default=DEFAULT_OUT_CORE_V2,
        help="Core users version 2 CSV output path.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_OUT_SUMMARY,
        help="Summary JSON output path.",
    )
    parser.add_argument(
        "--comments-threshold-1",
        type=int,
        default=5,
        help="First comment-count threshold for activity scoring.",
    )
    parser.add_argument(
        "--comments-threshold-2",
        type=int,
        default=20,
        help="Second comment-count threshold for activity scoring.",
    )
    parser.add_argument(
        "--months-threshold",
        type=int,
        default=2,
        help="Minimum active_months_target needed for one activity-score point.",
    )
    parser.add_argument(
        "--subreddits-threshold",
        type=int,
        default=2,
        help="Minimum n_distinct_target_subreddits needed for one activity-score point.",
    )
    parser.add_argument(
        "--core-v1-threshold",
        type=int,
        default=2,
        help="Activity score cutoff for core user version 1.",
    )
    parser.add_argument(
        "--core-v2-threshold",
        type=int,
        default=3,
        help="Activity score cutoff for core user version 2.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing outputs.",
    )
    return parser.parse_args()


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def validate_outputs(paths: List[Path], overwrite: bool) -> None:
    if overwrite:
        return
    existing = [path for path in paths if path.exists()]
    if existing:
        raise FileExistsError(
            "Output exists. Re-run with --overwrite to replace: "
            + ", ".join(str(path) for path in existing)
        )


def main() -> None:
    args = parse_args()
    if args.comments_threshold_1 < 1:
        raise ValueError("--comments-threshold-1 must be at least 1.")
    if args.comments_threshold_2 < args.comments_threshold_1:
        raise ValueError("--comments-threshold-2 must be >= --comments-threshold-1.")
    if args.months_threshold < 1:
        raise ValueError("--months-threshold must be at least 1.")
    if args.subreddits_threshold < 1:
        raise ValueError("--subreddits-threshold must be at least 1.")
    if args.core_v1_threshold < 0 or args.core_v2_threshold < 0:
        raise ValueError("Core thresholds must be non-negative.")
    if args.core_v2_threshold < args.core_v1_threshold:
        raise ValueError("--core-v2-threshold must be >= --core-v1-threshold.")

    input_path = Path(args.input)
    out_scored = Path(args.out_scored)
    out_core_v1 = Path(args.out_core_v1)
    out_core_v2 = Path(args.out_core_v2)
    out_summary = Path(args.out_summary)
    validate_outputs([out_scored, out_core_v1, out_core_v2, out_summary], overwrite=args.overwrite)

    if not input_path.exists():
        raise FileNotFoundError(f"Candidate user input not found: {input_path}")

    total_candidate_users = 0
    scored_users: List[Dict[str, str]] = []
    core_users_v1: List[Dict[str, str]] = []
    core_users_v2: List[Dict[str, str]] = []
    score_distribution = {str(score): 0 for score in range(5)}

    with input_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames
        if fieldnames is None:
            raise ValueError(f"Input CSV has no header: {input_path}")

        required = {
            "user_id",
            "author",
            "total_preban_comments_target",
            "first_comment_utc",
            "last_comment_utc",
            "n_distinct_target_subreddits",
            "active_months_target",
            "active_months_target_list",
        }
        missing = required.difference(fieldnames)
        if missing:
            raise ValueError(f"Input CSV missing required columns: {sorted(missing)}")

        for row in reader:
            total_candidate_users += 1
            total_comments = int(row["total_preban_comments_target"])
            active_months = int(row["active_months_target"])
            distinct_subreddits = int(row["n_distinct_target_subreddits"])

            volume_score_1 = int(total_comments >= args.comments_threshold_1)
            volume_score_2 = int(total_comments >= args.comments_threshold_2)
            persistence_score = int(active_months >= args.months_threshold)
            breadth_score = int(distinct_subreddits >= args.subreddits_threshold)

            activity_score = (
                volume_score_1
                + volume_score_2
                + persistence_score
                + breadth_score
            )

            if activity_score <= 1:
                activity_level = "low"
            elif activity_score == 2:
                activity_level = "medium"
            elif activity_score == 3:
                activity_level = "high"
            else:
                activity_level = "very_high"

            scored_row = dict(row)
            scored_row.update(
                {
                    "activity_score": str(activity_score),
                    "activity_level": activity_level,
                    "volume_score_1": str(volume_score_1),
                    "volume_score_2": str(volume_score_2),
                    "persistence_score": str(persistence_score),
                    "breadth_score": str(breadth_score),
                    "core_user_v1": str(int(activity_score >= args.core_v1_threshold)),
                    "core_user_v2": str(int(activity_score >= args.core_v2_threshold)),
                }
            )

            scored_users.append(scored_row)
            score_distribution[str(activity_score)] += 1

            if activity_score >= args.core_v1_threshold:
                core_users_v1.append(scored_row)
            if activity_score >= args.core_v2_threshold:
                core_users_v2.append(scored_row)

    scored_users.sort(
        key=lambda row: (-int(row["activity_score"]), -int(row["total_preban_comments_target"]), row["user_id"])
    )
    core_users_v1.sort(
        key=lambda row: (-int(row["activity_score"]), -int(row["total_preban_comments_target"]), row["user_id"])
    )
    core_users_v2.sort(
        key=lambda row: (-int(row["activity_score"]), -int(row["total_preban_comments_target"]), row["user_id"])
    )

    ensure_parent(out_scored)
    ensure_parent(out_core_v1)
    ensure_parent(out_core_v2)
    ensure_parent(out_summary)

    output_fieldnames = list(scored_users[0].keys()) if scored_users else [
            "user_id",
            "author",
            "total_preban_comments_target",
            "first_comment_utc",
            "last_comment_utc",
            "n_distinct_target_subreddits",
            "active_months_target",
            "active_months_target_list",
            "activity_score",
            "activity_level",
            "volume_score_1",
            "volume_score_2",
            "persistence_score",
            "breadth_score",
            "core_user_v1",
            "core_user_v2",
        ]

    with out_scored.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fieldnames)
        writer.writeheader()
        writer.writerows(scored_users)

    with out_core_v1.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fieldnames)
        writer.writeheader()
        writer.writerows(core_users_v1)

    with out_core_v2.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fieldnames)
        writer.writeheader()
        writer.writerows(core_users_v2)

    summary = {
        "input_candidate_users_csv": str(input_path),
        "scored_candidate_users_csv": str(out_scored),
        "core_users_v1_csv": str(out_core_v1),
        "core_users_v2_csv": str(out_core_v2),
        "total_candidate_users": total_candidate_users,
        "total_core_users_v1": len(core_users_v1),
        "total_core_users_v2": len(core_users_v2),
        "share_core_users_v1": round(len(core_users_v1) / total_candidate_users, 6)
        if total_candidate_users > 0 else 0.0,
        "share_core_users_v2": round(len(core_users_v2) / total_candidate_users, 6)
        if total_candidate_users > 0 else 0.0,
        "scoring_rule": {
            "comments_threshold_1": args.comments_threshold_1,
            "comments_threshold_2": args.comments_threshold_2,
            "months_threshold": args.months_threshold,
            "subreddits_threshold": args.subreddits_threshold,
            "core_v1_threshold": args.core_v1_threshold,
            "core_v2_threshold": args.core_v2_threshold,
        },
        "score_distribution": score_distribution,
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Scored candidate users written to: {out_scored.resolve()}")
    print(f"Core users v1 written to: {out_core_v1.resolve()}")
    print(f"Core users v2 written to: {out_core_v2.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")
    print(f"Total candidate users: {total_candidate_users}")
    print(f"Total core users v1: {len(core_users_v1)}")
    print(f"Total core users v2: {len(core_users_v2)}")


if __name__ == "__main__":
    main()
