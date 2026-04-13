import argparse
import csv
import json
import random
import shutil
from pathlib import Path
from typing import Dict, List, Set


DEFAULT_CORE_USERS = "02_users/core_users_v2.csv"
DEFAULT_SCORED_CANDIDATES = "02_users/candidate_users_scored.csv"
DEFAULT_PANEL = "03_panel/user_day_panel_20200329_20200929.csv"
DEFAULT_PANEL_SUMMARY = "04_outputs/diagnostics/user_day_panel_summary_20200329_20200929.json"
DEFAULT_CORE_SUMMARY = "04_outputs/0516UserDiagnostics/core_user_summary.json"
DEFAULT_METHOD_DOC = "05_docs/advisor_method_summary.md"
DEFAULT_PANEL_DOC = "05_docs/panel_variable_description.md"
DEFAULT_SCORING_DOC = "05_docs/activity_scoring_4point.md"
DEFAULT_SEND_LIST_DOC = "05_docs/advisor_send_list.md"
DEFAULT_EMAIL_DRAFT = "05_docs/advisor_email_draft.txt"
DEFAULT_OUT_DIR = "04_outputs/advisor_deliverables"
DEFAULT_SAMPLE_SIZE = 12
DEFAULT_RANDOM_SEED = 42


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a compact advisor-facing deliverables folder from existing outputs."
    )
    parser.add_argument("--core-users", default=DEFAULT_CORE_USERS, help="Core users CSV path.")
    parser.add_argument(
        "--scored-candidates",
        default=DEFAULT_SCORED_CANDIDATES,
        help="Scored candidate users CSV path.",
    )
    parser.add_argument("--panel", default=DEFAULT_PANEL, help="User-day panel CSV path.")
    parser.add_argument(
        "--panel-summary",
        default=DEFAULT_PANEL_SUMMARY,
        help="Panel summary JSON path.",
    )
    parser.add_argument(
        "--core-summary",
        default=DEFAULT_CORE_SUMMARY,
        help="Core-user summary JSON path.",
    )
    parser.add_argument(
        "--method-doc",
        default=DEFAULT_METHOD_DOC,
        help="Advisor-facing method summary document path.",
    )
    parser.add_argument(
        "--panel-doc",
        default=DEFAULT_PANEL_DOC,
        help="Panel variable description document path.",
    )
    parser.add_argument(
        "--scoring-doc",
        default=DEFAULT_SCORING_DOC,
        help="Activity scoring document path.",
    )
    parser.add_argument(
        "--send-list-doc",
        default=DEFAULT_SEND_LIST_DOC,
        help="Advisor send-list document path.",
    )
    parser.add_argument(
        "--email-draft",
        default=DEFAULT_EMAIL_DRAFT,
        help="Advisor email draft path.",
    )
    parser.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help="Directory for advisor-facing outputs.",
    )
    parser.add_argument(
        "--sample-size",
        type=int,
        default=DEFAULT_SAMPLE_SIZE,
        help="Number of core users to include in the panel sample.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_RANDOM_SEED,
        help="Random seed for deterministic sample selection.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing files in the output directory.",
    )
    return parser.parse_args()


def ensure_inputs(paths: List[Path]) -> None:
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise FileNotFoundError("Missing required input files: " + ", ".join(missing))


def validate_out_dir(path: Path, overwrite: bool) -> None:
    if path.exists() and any(path.iterdir()) and not overwrite:
        raise FileExistsError(
            f"Output directory is not empty: {path}. Re-run with --overwrite to replace files."
        )
    path.mkdir(parents=True, exist_ok=True)
    if overwrite:
        for child in path.iterdir():
            if child.is_file():
                child.unlink()


def load_json(path: Path) -> Dict[str, object]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def choose_sample_users(core_users_path: Path, sample_size: int, seed: int) -> List[Dict[str, str]]:
    with core_users_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    if sample_size < 1:
        raise ValueError("--sample-size must be at least 1.")
    if sample_size > len(rows):
        raise ValueError(
            f"--sample-size={sample_size} exceeds available core users ({len(rows)})."
        )

    score_groups: Dict[str, List[Dict[str, str]]] = {}
    for row in rows:
        score_groups.setdefault(row["activity_score"], []).append(row)

    rng = random.Random(seed)
    selected: List[Dict[str, str]] = []
    scores = sorted(score_groups.keys())

    while len(selected) < sample_size:
        made_progress = False
        for score in scores:
            candidates = [
                row for row in score_groups[score] if row["user_id"] not in {item["user_id"] for item in selected}
            ]
            if not candidates:
                continue
            selected.append(rng.choice(candidates))
            made_progress = True
            if len(selected) >= sample_size:
                break
        if not made_progress:
            break

    selected.sort(key=lambda row: (int(row["activity_score"]), -int(row["total_preban_comments_target"]), row["user_id"]))
    return selected


def write_sample_users_csv(path: Path, rows: List[Dict[str, str]]) -> None:
    if not rows:
        raise ValueError("No sample users selected.")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def write_panel_sample_csv(panel_path: Path, out_path: Path, sample_user_ids: Set[str]) -> int:
    written = 0
    with panel_path.open("r", newline="", encoding="utf-8") as src, out_path.open(
        "w", newline="", encoding="utf-8"
    ) as dst:
        reader = csv.DictReader(src)
        if reader.fieldnames is None:
            raise ValueError(f"Panel CSV has no header: {panel_path}")
        writer = csv.DictWriter(dst, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            if row["user_id"] in sample_user_ids:
                writer.writerow(row)
                written += 1
    return written


def copy_if_exists(src: Path, dst: Path) -> None:
    shutil.copy2(src, dst)


def count_csv_rows(path: Path) -> int:
    with path.open("r", newline="", encoding="utf-8") as handle:
        return sum(1 for _ in csv.DictReader(handle))


def main() -> None:
    args = parse_args()

    core_users_path = Path(args.core_users)
    scored_candidates_path = Path(args.scored_candidates)
    panel_path = Path(args.panel)
    panel_summary_path = Path(args.panel_summary)
    core_summary_path = Path(args.core_summary)
    method_doc_path = Path(args.method_doc)
    panel_doc_path = Path(args.panel_doc)
    scoring_doc_path = Path(args.scoring_doc)
    send_list_doc_path = Path(args.send_list_doc)
    email_draft_path = Path(args.email_draft)
    out_dir = Path(args.out_dir)

    ensure_inputs(
        [
            core_users_path,
            scored_candidates_path,
            panel_path,
            panel_summary_path,
            core_summary_path,
            method_doc_path,
            panel_doc_path,
            scoring_doc_path,
            send_list_doc_path,
            email_draft_path,
        ]
    )
    validate_out_dir(out_dir, overwrite=args.overwrite)

    sample_users = choose_sample_users(core_users_path, args.sample_size, args.seed)
    sample_user_ids = {row["user_id"] for row in sample_users}

    sample_users_csv = out_dir / "core_users_v2_sample_users.csv"
    panel_sample_csv = out_dir / "user_day_panel_sample_20200329_20200929.csv"
    manifest_json = out_dir / "deliverables_manifest.json"
    advisor_method_summary_json = out_dir / "advisor_method_summary.json"

    write_sample_users_csv(sample_users_csv, sample_users)
    panel_rows_written = write_panel_sample_csv(panel_path, panel_sample_csv, sample_user_ids)

    panel_summary = load_json(panel_summary_path)
    core_summary = load_json(core_summary_path)
    total_candidates = count_csv_rows(scored_candidates_path)
    total_core_users_v2 = count_csv_rows(core_users_path)

    copy_if_exists(panel_summary_path, out_dir / panel_summary_path.name)
    copy_if_exists(core_summary_path, out_dir / core_summary_path.name)
    copy_if_exists(method_doc_path, out_dir / method_doc_path.name)
    copy_if_exists(panel_doc_path, out_dir / panel_doc_path.name)
    copy_if_exists(scoring_doc_path, out_dir / scoring_doc_path.name)
    copy_if_exists(send_list_doc_path, out_dir / send_list_doc_path.name)
    copy_if_exists(email_draft_path, out_dir / email_draft_path.name)

    advisor_method_summary = {
        "treated_subreddits_count": 15,
        "treated_subreddit_user_identification_window_utc": {
            "start": "2019-11-01T00:00:00Z",
            "end": "2020-04-10T00:00:00Z",
        },
        "platform_wide_panel_window_utc": {
            "start": "2020-03-29T00:00:00Z",
            "end": "2020-09-29T00:00:00Z",
        },
        "user_identifier": "author_fullname",
        "candidate_user_definition": (
            "All users with at least one pre-ban comment in a treated subreddit."
        ),
        "candidate_users_count": total_candidates,
        "core_user_definition": (
            "core_users_v2 = users with activity_score >= 3 under the existing 4-point rule."
        ),
        "core_users_v2_count": total_core_users_v2,
        "panel_user_count": panel_summary["total_unique_users"],
        "panel_user_day_rows": panel_summary["total_user_day_rows"],
        "panel_output_csv": panel_summary["output_panel_csv"],
    }
    with advisor_method_summary_json.open("w", encoding="utf-8") as handle:
        json.dump(advisor_method_summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    manifest = {
        "advisor_method_summary": advisor_method_summary,
        "core_user_summary": core_summary,
        "full_panel_summary": panel_summary,
        "panel_rows_in_sample": panel_rows_written,
        "panel_sample_csv": str(panel_sample_csv),
        "random_seed": args.seed,
        "sample_size_realized": len(sample_users),
        "sample_size_requested": args.sample_size,
        "sample_users_csv": str(sample_users_csv),
        "sampling_method": (
            "Deterministic random sample of core_users_v2 users using a fixed seed, "
            "cycling across available activity-score groups."
        ),
    }

    with manifest_json.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Advisor deliverables written to: {out_dir.resolve()}")
    print(f"Sample users: {len(sample_users)}")
    print(f"Sample panel rows: {panel_rows_written}")


if __name__ == "__main__":
    main()
