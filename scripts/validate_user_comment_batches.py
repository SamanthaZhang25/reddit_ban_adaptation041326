import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from tqdm import tqdm


UTC = timezone.utc
ISO_Z_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

DEFAULT_INPUT_ROOT = "00_raw_data/user_comments"
DEFAULT_OUT_BATCH_SUMMARY = "04_outputs/diagnostics/user_comment_batches_summary.csv"
DEFAULT_OUT_USER_SUMMARY = "04_outputs/diagnostics/user_comment_user_summary.csv"
DEFAULT_OUT_GLOBAL_SUMMARY = "04_outputs/diagnostics/user_comment_batches_global_summary.json"


@dataclass
class BatchStats:
    batch_file: str
    file_size_bytes: int
    total_rows: int = 0
    malformed_json_rows: int = 0
    missing_created_utc_rows: int = 0
    missing_source_user_id_rows: int = 0
    missing_source_query_author_rows: int = 0
    min_created_ts: Optional[int] = None
    max_created_ts: Optional[int] = None
    unique_source_user_ids: int = 0
    unique_comment_ids: int = 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate platform-wide user-comment batch outputs."
    )
    parser.add_argument(
        "--input-root",
        default=DEFAULT_INPUT_ROOT,
        help="Directory containing batch JSONL files.",
    )
    parser.add_argument(
        "--out-batch-summary",
        default=DEFAULT_OUT_BATCH_SUMMARY,
        help="CSV output for per-batch summary.",
    )
    parser.add_argument(
        "--out-user-summary",
        default=DEFAULT_OUT_USER_SUMMARY,
        help="CSV output for per-user summary.",
    )
    parser.add_argument(
        "--out-global-summary",
        default=DEFAULT_OUT_GLOBAL_SUMMARY,
        help="JSON output for global summary.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing outputs.",
    )
    return parser.parse_args()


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


def format_iso_z_from_ts(value: Optional[int]) -> str:
    if value is None:
        return ""
    return datetime.fromtimestamp(value, tz=UTC).strftime(ISO_Z_FORMAT)


def discover_batch_files(input_root: Path) -> List[Path]:
    files = sorted(input_root.glob("core_users_v2_batch_*.jsonl"))
    if not files:
        raise FileNotFoundError(f"No batch files found under {input_root}")
    return files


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
    out_batch_summary = Path(args.out_batch_summary)
    out_user_summary = Path(args.out_user_summary)
    out_global_summary = Path(args.out_global_summary)
    validate_outputs(
        (out_batch_summary, out_user_summary, out_global_summary),
        overwrite=args.overwrite,
    )

    batch_files = discover_batch_files(input_root)

    batch_stats_rows: List[BatchStats] = []
    user_stats: Dict[str, Dict[str, object]] = {}
    total_rows = 0
    malformed_json_rows = 0
    missing_created_utc_rows = 0
    missing_source_user_id_rows = 0
    missing_source_query_author_rows = 0
    global_min_created_ts: Optional[int] = None
    global_max_created_ts: Optional[int] = None
    seen_batch_numbers = []

    for path in batch_files:
        batch_number = path.stem.split("_")[-1]
        seen_batch_numbers.append(int(batch_number))
        stats = BatchStats(
            batch_file=path.name,
            file_size_bytes=path.stat().st_size,
        )
        seen_user_ids = set()
        seen_comment_ids = set()

        try:
            for row in stream_jsonl(path):
                stats.total_rows += 1
                total_rows += 1

                source_user_id = str(row.get("source_user_id", "")).strip()
                source_author = str(row.get("source_query_author", "")).strip()
                comment_id = str(row.get("id", "")).strip()

                if not source_user_id:
                    stats.missing_source_user_id_rows += 1
                    missing_source_user_id_rows += 1
                    continue
                if not source_author:
                    stats.missing_source_query_author_rows += 1
                    missing_source_query_author_rows += 1

                created_raw = row.get("created_utc")
                if created_raw is None:
                    stats.missing_created_utc_rows += 1
                    missing_created_utc_rows += 1
                    continue

                created_ts = int(created_raw)
                stats.min_created_ts = (
                    created_ts if stats.min_created_ts is None else min(stats.min_created_ts, created_ts)
                )
                stats.max_created_ts = (
                    created_ts if stats.max_created_ts is None else max(stats.max_created_ts, created_ts)
                )
                global_min_created_ts = (
                    created_ts if global_min_created_ts is None else min(global_min_created_ts, created_ts)
                )
                global_max_created_ts = (
                    created_ts if global_max_created_ts is None else max(global_max_created_ts, created_ts)
                )

                seen_user_ids.add(source_user_id)
                if comment_id:
                    seen_comment_ids.add(comment_id)

                user_row = user_stats.get(source_user_id)
                if user_row is None:
                    user_stats[source_user_id] = {
                        "source_user_id": source_user_id,
                        "source_query_author": source_author,
                        "total_comments": 1,
                        "first_comment_utc": created_ts,
                        "last_comment_utc": created_ts,
                        "n_distinct_subreddits": {str(row.get("subreddit", "")).strip()},
                        "n_batches_present": {path.name},
                    }
                else:
                    user_row["total_comments"] = int(user_row["total_comments"]) + 1
                    user_row["first_comment_utc"] = min(int(user_row["first_comment_utc"]), created_ts)
                    user_row["last_comment_utc"] = max(int(user_row["last_comment_utc"]), created_ts)
                    user_row["n_distinct_subreddits"].add(str(row.get("subreddit", "")).strip())
                    user_row["n_batches_present"].add(path.name)
        except json.JSONDecodeError:
            stats.malformed_json_rows += 1
            malformed_json_rows += 1

        stats.unique_source_user_ids = len(seen_user_ids)
        stats.unique_comment_ids = len(seen_comment_ids)
        batch_stats_rows.append(stats)

    ensure_parent(out_batch_summary)
    ensure_parent(out_user_summary)
    ensure_parent(out_global_summary)

    with out_batch_summary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "batch_file",
                "file_size_bytes",
                "total_rows",
                "malformed_json_rows",
                "missing_created_utc_rows",
                "missing_source_user_id_rows",
                "missing_source_query_author_rows",
                "unique_source_user_ids",
                "unique_comment_ids",
                "min_created_utc",
                "max_created_utc",
            ],
        )
        writer.writeheader()
        for stats in batch_stats_rows:
            writer.writerow(
                {
                    "batch_file": stats.batch_file,
                    "file_size_bytes": stats.file_size_bytes,
                    "total_rows": stats.total_rows,
                    "malformed_json_rows": stats.malformed_json_rows,
                    "missing_created_utc_rows": stats.missing_created_utc_rows,
                    "missing_source_user_id_rows": stats.missing_source_user_id_rows,
                    "missing_source_query_author_rows": stats.missing_source_query_author_rows,
                    "unique_source_user_ids": stats.unique_source_user_ids,
                    "unique_comment_ids": stats.unique_comment_ids,
                    "min_created_utc": format_iso_z_from_ts(stats.min_created_ts),
                    "max_created_utc": format_iso_z_from_ts(stats.max_created_ts),
                }
            )

    with out_user_summary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "source_user_id",
                "source_query_author",
                "total_comments",
                "first_comment_utc",
                "last_comment_utc",
                "n_distinct_subreddits",
                "n_batches_present",
            ],
        )
        writer.writeheader()
        for user_id in sorted(user_stats):
            row = user_stats[user_id]
            writer.writerow(
                {
                    "source_user_id": row["source_user_id"],
                    "source_query_author": row["source_query_author"],
                    "total_comments": row["total_comments"],
                    "first_comment_utc": format_iso_z_from_ts(int(row["first_comment_utc"])),
                    "last_comment_utc": format_iso_z_from_ts(int(row["last_comment_utc"])),
                    "n_distinct_subreddits": len(row["n_distinct_subreddits"]),
                    "n_batches_present": len(row["n_batches_present"]),
                }
            )

    expected_batches = list(range(min(seen_batch_numbers), max(seen_batch_numbers) + 1)) if seen_batch_numbers else []
    missing_batches = sorted(set(expected_batches).difference(seen_batch_numbers))

    global_summary = {
        "input_root": str(input_root),
        "total_batch_files": len(batch_files),
        "min_batch_number": min(seen_batch_numbers) if seen_batch_numbers else None,
        "max_batch_number": max(seen_batch_numbers) if seen_batch_numbers else None,
        "missing_batch_numbers": missing_batches,
        "total_rows": total_rows,
        "total_unique_users_observed": len(user_stats),
        "malformed_json_rows": malformed_json_rows,
        "missing_created_utc_rows": missing_created_utc_rows,
        "missing_source_user_id_rows": missing_source_user_id_rows,
        "missing_source_query_author_rows": missing_source_query_author_rows,
        "global_min_created_utc": format_iso_z_from_ts(global_min_created_ts),
        "global_max_created_utc": format_iso_z_from_ts(global_max_created_ts),
        "batch_summary_csv": str(out_batch_summary),
        "user_summary_csv": str(out_user_summary),
    }
    with out_global_summary.open("w", encoding="utf-8") as handle:
        json.dump(global_summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Batch summary written to: {out_batch_summary.resolve()}")
    print(f"User summary written to: {out_user_summary.resolve()}")
    print(f"Global summary written to: {out_global_summary.resolve()}")


if __name__ == "__main__":
    main()
