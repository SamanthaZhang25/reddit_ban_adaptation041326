import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from tqdm import tqdm


UTC = timezone.utc
ISO_Z_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

DEFAULT_INPUT_ROOT = "00_raw_data/Subreddit_preban_comments_data-tool"
DEFAULT_OUT_USERS = "02_users/candidate_users.csv"
DEFAULT_OUT_SUMMARY = "04_outputs/diagnostics/candidate_user_summary.json"
DEFAULT_OUT_SUBREDDITS = "04_outputs/diagnostics/candidate_users_per_subreddit.csv"

TARGET_SUBREDDITS = [
    "chapotraphouse",
    "the_donald",
    "darkhumorandmemes",
    "consumeproduct",
    "gendercritical",
    "thenewright",
    "soyboys",
    "shitneoconssay",
    "debatealtright",
    "darkjokecentral",
    "wojak",
    "hatecrimehoaxes",
    "ccj2",
    "imgoingtohellforthis2",
    "oandaexclusiveforum",
]

MONTH_ORDER = [
    "2019-11",
    "2019-12",
    "2020-01",
    "2020-02",
    "2020-03",
    "2020-04",
]


@dataclass
class UserAgg:
    user_id: str
    author: str
    total_preban_comments_target: int
    first_comment_ts: int
    last_comment_ts: int
    subreddit_mask: int
    month_mask: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract the broad candidate user pool from pre-ban treated-subreddit comments."
    )
    parser.add_argument(
        "--input-root",
        default=DEFAULT_INPUT_ROOT,
        help="Directory containing KPI tool JSONL files.",
    )
    parser.add_argument(
        "--out-users",
        default=DEFAULT_OUT_USERS,
        help="Candidate users CSV output path.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_OUT_SUMMARY,
        help="Summary JSON output path.",
    )
    parser.add_argument(
        "--out-subreddits",
        default=DEFAULT_OUT_SUBREDDITS,
        help="Users-per-subreddit CSV output path.",
    )
    parser.add_argument(
        "--start",
        default="2019-11-01T00:00:00Z",
        help="Inclusive UTC window start.",
    )
    parser.add_argument(
        "--end",
        default="2020-04-10T00:00:00Z",
        help="Exclusive UTC window end.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing outputs.",
    )
    return parser.parse_args()


def parse_iso_z(value: str) -> datetime:
    return datetime.strptime(value, ISO_Z_FORMAT).replace(tzinfo=UTC)


def format_iso_z_from_ts(value: int) -> str:
    return datetime.fromtimestamp(value, tz=UTC).strftime(ISO_Z_FORMAT)


def month_key_from_ts(value: int) -> str:
    return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m")


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def discover_input_files(input_root: Path) -> List[Path]:
    files = sorted(
        path
        for path in input_root.glob("*.jsonl")
        if path.is_file() and path.name != ".DS_Store"
    )
    if not files:
        raise FileNotFoundError(f"No JSONL files found under {input_root}")
    return files


def validate_outputs(paths: Iterable[Path], overwrite: bool) -> None:
    if overwrite:
        return
    existing = [path for path in paths if path.exists()]
    if existing:
        raise FileExistsError(
            "Output exists. Re-run with --overwrite to replace: "
            + ", ".join(str(path) for path in existing)
        )


def normalize_user_id(row: Dict[str, object]) -> Optional[str]:
    value = row.get("author_fullname")
    if value is None:
        return None
    user_id = str(value).strip()
    return user_id or None


def normalize_author(row: Dict[str, object]) -> str:
    value = row.get("author")
    if value is None:
        return ""
    return str(value).strip()


def normalize_subreddit(row: Dict[str, object]) -> str:
    value = row.get("subreddit")
    if value is None:
        return ""
    return str(value).strip().lower()


def bit_count(value: int) -> int:
    return bin(value).count("1")


def month_list_from_mask(mask: int) -> str:
    months = [month for idx, month in enumerate(MONTH_ORDER) if mask & (1 << idx)]
    return ",".join(months)


def stream_jsonl(path: Path) -> Iterable[Dict[str, object]]:
    file_size = path.stat().st_size
    with path.open("rb") as handle, tqdm(
        total=file_size,
        desc=path.name,
        unit="B",
        unit_scale=True,
        dynamic_ncols=True,
        leave=False,
    ) as progress:
        for raw_line in handle:
            progress.update(len(raw_line))
            if not raw_line.strip():
                continue
            yield json.loads(raw_line)


def main() -> None:
    args = parse_args()

    input_root = Path(args.input_root)
    out_users = Path(args.out_users)
    out_summary = Path(args.out_summary)
    out_subreddits = Path(args.out_subreddits)
    validate_outputs((out_users, out_summary, out_subreddits), overwrite=args.overwrite)

    start_dt = parse_iso_z(args.start)
    end_dt = parse_iso_z(args.end)
    start_ts = int(start_dt.timestamp())
    end_ts = int(end_dt.timestamp())
    if end_ts <= start_ts:
        raise ValueError("End must be after start.")

    input_files = discover_input_files(input_root)
    target_subreddit_bits = {subreddit: idx for idx, subreddit in enumerate(TARGET_SUBREDDITS)}
    month_bits = {month: idx for idx, month in enumerate(MONTH_ORDER)}

    user_aggs: Dict[str, UserAgg] = {}
    total_rows = 0
    valid_rows = 0
    invalid_missing_user_id_count = 0
    malformed_json_count = 0
    out_of_window_count = 0
    non_target_subreddit_count = 0
    duplicate_comment_id_count = 0
    seen_comment_ids = set()
    subreddit_comment_rows = {subreddit: 0 for subreddit in TARGET_SUBREDDITS}
    subreddit_invalid_user_rows = {subreddit: 0 for subreddit in TARGET_SUBREDDITS}

    for path in input_files:
        for row in stream_jsonl(path):
            total_rows += 1

            try:
                created_ts = int(row["created_utc"])
            except Exception:
                malformed_json_count += 1
                continue

            if created_ts < start_ts or created_ts >= end_ts:
                out_of_window_count += 1
                continue

            subreddit = normalize_subreddit(row)
            if subreddit not in target_subreddit_bits:
                non_target_subreddit_count += 1
                continue

            comment_id = str(row.get("id", "")).strip()
            if comment_id:
                if comment_id in seen_comment_ids:
                    duplicate_comment_id_count += 1
                    continue
                seen_comment_ids.add(comment_id)

            user_id = normalize_user_id(row)
            if user_id is None:
                invalid_missing_user_id_count += 1
                subreddit_invalid_user_rows[subreddit] += 1
                continue

            author = normalize_author(row)
            month_key = month_key_from_ts(created_ts)
            if month_key not in month_bits:
                out_of_window_count += 1
                continue

            subreddit_mask = 1 << target_subreddit_bits[subreddit]
            month_mask = 1 << month_bits[month_key]
            agg = user_aggs.get(user_id)

            if agg is None:
                user_aggs[user_id] = UserAgg(
                    user_id=user_id,
                    author=author,
                    total_preban_comments_target=1,
                    first_comment_ts=created_ts,
                    last_comment_ts=created_ts,
                    subreddit_mask=subreddit_mask,
                    month_mask=month_mask,
                )
            else:
                agg.total_preban_comments_target += 1
                agg.first_comment_ts = min(agg.first_comment_ts, created_ts)
                agg.last_comment_ts = max(agg.last_comment_ts, created_ts)
                agg.subreddit_mask |= subreddit_mask
                agg.month_mask |= month_mask
                if not agg.author and author:
                    agg.author = author

            valid_rows += 1
            subreddit_comment_rows[subreddit] += 1

    ensure_parent(out_users)
    ensure_parent(out_summary)
    ensure_parent(out_subreddits)

    users_sorted = sorted(user_aggs.values(), key=lambda row: row.user_id)
    with out_users.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "user_id",
                "author",
                "total_preban_comments_target",
                "first_comment_utc",
                "last_comment_utc",
                "n_distinct_target_subreddits",
                "active_months_target",
                "active_months_target_list",
            ],
        )
        writer.writeheader()
        for agg in users_sorted:
            writer.writerow(
                {
                    "user_id": agg.user_id,
                    "author": agg.author,
                    "total_preban_comments_target": agg.total_preban_comments_target,
                    "first_comment_utc": format_iso_z_from_ts(agg.first_comment_ts),
                    "last_comment_utc": format_iso_z_from_ts(agg.last_comment_ts),
                    "n_distinct_target_subreddits": bit_count(agg.subreddit_mask),
                    "active_months_target": bit_count(agg.month_mask),
                    "active_months_target_list": month_list_from_mask(agg.month_mask),
                }
            )

    with out_subreddits.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "subreddit",
                "candidate_users",
                "valid_comment_rows",
                "invalid_missing_user_id_rows",
            ],
        )
        writer.writeheader()
        for subreddit, bit_idx in sorted(target_subreddit_bits.items()):
            subreddit_mask = 1 << bit_idx
            candidate_users = sum(
                1 for agg in users_sorted if agg.subreddit_mask & subreddit_mask
            )
            writer.writerow(
                {
                    "subreddit": subreddit,
                    "candidate_users": candidate_users,
                    "valid_comment_rows": subreddit_comment_rows[subreddit],
                    "invalid_missing_user_id_rows": subreddit_invalid_user_rows[subreddit],
                }
            )

    summary = {
        "input_root": str(input_root),
        "window_start_utc": args.start,
        "window_end_utc": args.end,
        "input_files": [str(path) for path in input_files],
        "total_input_files": len(input_files),
        "total_rows_scanned": total_rows,
        "valid_comment_rows_used": valid_rows,
        "total_candidate_users": len(users_sorted),
        "invalid_missing_user_id_count": invalid_missing_user_id_count,
        "malformed_json_count": malformed_json_count,
        "out_of_window_count": out_of_window_count,
        "non_target_subreddit_count": non_target_subreddit_count,
        "duplicate_comment_id_count": duplicate_comment_id_count,
        "candidate_users_csv": str(out_users),
        "candidate_users_per_subreddit_csv": str(out_subreddits),
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Candidate users written to: {out_users.resolve()}")
    print(f"Users-per-subreddit written to: {out_subreddits.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")
    print(f"Total candidate users: {len(users_sorted)}")
    print(f"Invalid/missing user_id count: {invalid_missing_user_id_count}")


if __name__ == "__main__":
    main()
