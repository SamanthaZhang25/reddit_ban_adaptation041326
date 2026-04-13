import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from tqdm import tqdm


UTC = timezone.utc
ISO_Z_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

DEFAULT_INPUT_ROOT = "00_raw_data/Subreddit_preban_comments_data-tool"
DEFAULT_OUT_FILE_SUMMARY = "04_outputs/diagnostics/subreddit_dataset_file_summary.csv"
DEFAULT_OUT_DAY_COUNTS = "04_outputs/diagnostics/subreddit_dataset_day_counts.csv"
DEFAULT_OUT_COVERAGE_SUMMARY = "04_outputs/diagnostics/subreddit_dataset_coverage_summary.csv"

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


@dataclass
class FileStats:
    subreddit: str
    file_name: str
    file_size_bytes: int
    total_rows: int = 0
    in_window_rows: int = 0
    out_of_window_rows: int = 0
    malformed_json_rows: int = 0
    missing_created_utc_rows: int = 0
    missing_author_fullname_rows: int = 0
    missing_author_rows: int = 0
    missing_subreddit_rows: int = 0
    missing_subreddit_id_rows: int = 0
    duplicate_comment_id_rows: int = 0
    min_created_ts: Optional[int] = None
    max_created_ts: Optional[int] = None
    distinct_subreddit_values: Optional[str] = None
    distinct_subreddit_id_values: Optional[str] = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate KPI pre-ban subreddit comment dataset completeness and coverage."
    )
    parser.add_argument(
        "--input-root",
        default=DEFAULT_INPUT_ROOT,
        help="Directory containing KPI tool JSONL files.",
    )
    parser.add_argument(
        "--out-file-summary",
        default=DEFAULT_OUT_FILE_SUMMARY,
        help="CSV output for file-level summary.",
    )
    parser.add_argument(
        "--out-day-counts",
        default=DEFAULT_OUT_DAY_COUNTS,
        help="CSV output for subreddit-day counts.",
    )
    parser.add_argument(
        "--out-coverage-summary",
        default=DEFAULT_OUT_COVERAGE_SUMMARY,
        help="CSV output for per-subreddit coverage summary.",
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


def format_iso_z_from_ts(value: Optional[int]) -> str:
    if value is None:
        return ""
    return datetime.fromtimestamp(value, tz=UTC).strftime(ISO_Z_FORMAT)


def day_key_from_ts(value: int) -> str:
    return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d")


def daterange(start: datetime, end: datetime) -> Iterable[datetime]:
    cursor = start
    while cursor < end:
        yield cursor
        cursor += timedelta(days=1)


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def validate_outputs(paths: Iterable[Path], overwrite: bool) -> None:
    if overwrite:
        return
    existing = [path for path in paths if path.exists()]
    if existing:
        raise FileExistsError(
            "Output exists. Re-run with --overwrite to replace: "
            + ", ".join(str(path) for path in existing)
        )


def discover_input_files(input_root: Path) -> List[Path]:
    files = sorted(path for path in input_root.glob("*.jsonl") if path.is_file())
    if not files:
        raise FileNotFoundError(f"No JSONL files found under {input_root}")
    return files


def extract_expected_subreddit(file_name: str) -> str:
    prefix = "r_"
    suffix = "_comments.jsonl"
    if not file_name.startswith(prefix) or not file_name.endswith(suffix):
        raise ValueError(f"Unexpected file naming pattern: {file_name}")
    return file_name[len(prefix) : -len(suffix)]


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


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
    out_file_summary = Path(args.out_file_summary)
    out_day_counts = Path(args.out_day_counts)
    out_coverage_summary = Path(args.out_coverage_summary)
    validate_outputs(
        (out_file_summary, out_day_counts, out_coverage_summary),
        overwrite=args.overwrite,
    )

    start_dt = parse_iso_z(args.start)
    end_dt = parse_iso_z(args.end)
    start_ts = int(start_dt.timestamp())
    end_ts = int(end_dt.timestamp())
    if end_ts <= start_ts:
        raise ValueError("End must be after start.")

    files = discover_input_files(input_root)
    file_stats: List[FileStats] = []
    day_counts: Dict[str, Dict[str, int]] = {
        subreddit: {day.strftime("%Y-%m-%d"): 0 for day in daterange(start_dt, end_dt)}
        for subreddit in TARGET_SUBREDDITS
    }

    for path in files:
        expected_subreddit = extract_expected_subreddit(path.name)
        if expected_subreddit not in TARGET_SUBREDDITS:
            raise ValueError(f"Unexpected subreddit file: {path.name}")

        stats = FileStats(
            subreddit=expected_subreddit,
            file_name=path.name,
            file_size_bytes=path.stat().st_size,
        )
        seen_comment_ids = set()
        subreddit_values = set()
        subreddit_id_values = set()

        try:
            iterator = stream_jsonl(path)
            for row in iterator:
                stats.total_rows += 1

                try:
                    created_raw = row["created_utc"]
                    created_ts = int(created_raw)
                except Exception:
                    stats.missing_created_utc_rows += 1
                    continue

                comment_id = normalize_text(row.get("id"))
                if comment_id:
                    if comment_id in seen_comment_ids:
                        stats.duplicate_comment_id_rows += 1
                    else:
                        seen_comment_ids.add(comment_id)

                author_fullname = normalize_text(row.get("author_fullname"))
                author = normalize_text(row.get("author"))
                subreddit = normalize_text(row.get("subreddit"))
                subreddit_id = normalize_text(row.get("subreddit_id"))

                if not author_fullname:
                    stats.missing_author_fullname_rows += 1
                if not author:
                    stats.missing_author_rows += 1
                if not subreddit:
                    stats.missing_subreddit_rows += 1
                if not subreddit_id:
                    stats.missing_subreddit_id_rows += 1

                if subreddit:
                    subreddit_values.add(subreddit)
                if subreddit_id:
                    subreddit_id_values.add(subreddit_id)

                if created_ts < start_ts or created_ts >= end_ts:
                    stats.out_of_window_rows += 1
                    continue

                stats.in_window_rows += 1
                stats.min_created_ts = (
                    created_ts
                    if stats.min_created_ts is None
                    else min(stats.min_created_ts, created_ts)
                )
                stats.max_created_ts = (
                    created_ts
                    if stats.max_created_ts is None
                    else max(stats.max_created_ts, created_ts)
                )

                day_key = day_key_from_ts(created_ts)
                day_counts[expected_subreddit][day_key] += 1
        except json.JSONDecodeError:
            stats.malformed_json_rows += 1

        stats.distinct_subreddit_values = ",".join(sorted(subreddit_values))
        stats.distinct_subreddit_id_values = ",".join(sorted(subreddit_id_values))
        file_stats.append(stats)

    ensure_parent(out_file_summary)
    ensure_parent(out_day_counts)
    ensure_parent(out_coverage_summary)

    with out_file_summary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "subreddit",
                "file_name",
                "file_size_bytes",
                "total_rows",
                "in_window_rows",
                "out_of_window_rows",
                "malformed_json_rows",
                "missing_created_utc_rows",
                "missing_author_fullname_rows",
                "missing_author_rows",
                "missing_subreddit_rows",
                "missing_subreddit_id_rows",
                "duplicate_comment_id_rows",
                "min_created_utc",
                "max_created_utc",
                "distinct_subreddit_values",
                "distinct_subreddit_id_values",
            ],
        )
        writer.writeheader()
        for stats in sorted(file_stats, key=lambda row: row.subreddit):
            writer.writerow(
                {
                    "subreddit": stats.subreddit,
                    "file_name": stats.file_name,
                    "file_size_bytes": stats.file_size_bytes,
                    "total_rows": stats.total_rows,
                    "in_window_rows": stats.in_window_rows,
                    "out_of_window_rows": stats.out_of_window_rows,
                    "malformed_json_rows": stats.malformed_json_rows,
                    "missing_created_utc_rows": stats.missing_created_utc_rows,
                    "missing_author_fullname_rows": stats.missing_author_fullname_rows,
                    "missing_author_rows": stats.missing_author_rows,
                    "missing_subreddit_rows": stats.missing_subreddit_rows,
                    "missing_subreddit_id_rows": stats.missing_subreddit_id_rows,
                    "duplicate_comment_id_rows": stats.duplicate_comment_id_rows,
                    "min_created_utc": format_iso_z_from_ts(stats.min_created_ts),
                    "max_created_utc": format_iso_z_from_ts(stats.max_created_ts),
                    "distinct_subreddit_values": stats.distinct_subreddit_values,
                    "distinct_subreddit_id_values": stats.distinct_subreddit_id_values,
                }
            )

    with out_day_counts.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["subreddit", "date", "comment_rows"],
        )
        writer.writeheader()
        for subreddit in TARGET_SUBREDDITS:
            for day in sorted(day_counts[subreddit]):
                writer.writerow(
                    {
                        "subreddit": subreddit,
                        "date": day,
                        "comment_rows": day_counts[subreddit][day],
                    }
                )

    with out_coverage_summary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "subreddit",
                "in_window_rows",
                "days_with_data",
                "zero_days",
                "first_day_with_data",
                "last_day_with_data",
                "missing_author_fullname_rate",
                "duplicate_comment_id_rows",
            ],
        )
        writer.writeheader()
        stats_by_subreddit = {stats.subreddit: stats for stats in file_stats}
        for subreddit in TARGET_SUBREDDITS:
            stats = stats_by_subreddit[subreddit]
            rows = day_counts[subreddit]
            nonzero_days = [day for day, count in rows.items() if count > 0]
            total_days = len(rows)
            missing_author_fullname_rate = (
                stats.missing_author_fullname_rows / stats.total_rows
                if stats.total_rows > 0
                else 0.0
            )
            writer.writerow(
                {
                    "subreddit": subreddit,
                    "in_window_rows": stats.in_window_rows,
                    "days_with_data": len(nonzero_days),
                    "zero_days": total_days - len(nonzero_days),
                    "first_day_with_data": nonzero_days[0] if nonzero_days else "",
                    "last_day_with_data": nonzero_days[-1] if nonzero_days else "",
                    "missing_author_fullname_rate": f"{missing_author_fullname_rate:.6f}",
                    "duplicate_comment_id_rows": stats.duplicate_comment_id_rows,
                }
            )

    print(f"File summary written to: {out_file_summary.resolve()}")
    print(f"Day counts written to: {out_day_counts.resolve()}")
    print(f"Coverage summary written to: {out_coverage_summary.resolve()}")


if __name__ == "__main__":
    main()
