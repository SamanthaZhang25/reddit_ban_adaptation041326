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
DEFAULT_OUT_CSV = "01_clean_data/platform_comments.csv"
DEFAULT_OUT_SUMMARY = "04_outputs/diagnostics/clean_comments_summary.json"


@dataclass
class CleanStats:
    total_rows_scanned: int = 0
    total_rows_written: int = 0
    malformed_json_rows: int = 0
    missing_user_id_rows: int = 0
    missing_author_rows: int = 0
    missing_comment_id_rows: int = 0
    missing_created_utc_rows: int = 0
    missing_subreddit_rows: int = 0
    duplicate_comment_rows: int = 0
    min_created_ts: Optional[int] = None
    max_created_ts: Optional[int] = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Clean platform-wide user comment batches into a standardized comment-level dataset."
    )
    parser.add_argument(
        "--input-root",
        default=DEFAULT_INPUT_ROOT,
        help="Directory containing raw user-comment batch JSONL files.",
    )
    parser.add_argument(
        "--out-csv",
        default=DEFAULT_OUT_CSV,
        help="Output CSV path for cleaned comments.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_OUT_SUMMARY,
        help="Output JSON path for cleaning summary.",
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


def format_iso_z_from_ts(value: int) -> str:
    return datetime.fromtimestamp(value, tz=UTC).strftime(ISO_Z_FORMAT)


def format_date_utc_from_ts(value: int) -> str:
    return datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d")


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def main() -> None:
    args = parse_args()

    input_root = Path(args.input_root)
    out_csv = Path(args.out_csv)
    out_summary = Path(args.out_summary)
    validate_outputs((out_csv, out_summary), overwrite=args.overwrite)

    batch_files = discover_batch_files(input_root)
    ensure_parent(out_csv)
    ensure_parent(out_summary)

    stats = CleanStats()
    seen_comment_ids = set()

    fieldnames = [
        "user_id",
        "author",
        "comment_id",
        "created_utc",
        "created_at_utc",
        "date_utc",
        "subreddit",
        "parent_id",
        "link_id",
        "score",
        "body",
        "source_batch_file",
    ]

    if args.overwrite and out_csv.exists():
        out_csv.unlink()
    if args.overwrite and out_summary.exists():
        out_summary.unlink()

    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()

        for path in batch_files:
            try:
                iterator = stream_jsonl(path)
                for row in iterator:
                    stats.total_rows_scanned += 1

                    user_id = normalize_text(row.get("source_user_id"))
                    author = normalize_text(row.get("source_query_author"))
                    comment_id = normalize_text(row.get("id"))
                    subreddit = normalize_text(row.get("subreddit"))
                    parent_id = normalize_text(row.get("parent_id"))
                    link_id = normalize_text(row.get("link_id"))
                    body = "" if row.get("body") is None else str(row.get("body"))

                    if not user_id:
                        stats.missing_user_id_rows += 1
                        continue
                    if not author:
                        stats.missing_author_rows += 1
                        continue
                    if not comment_id:
                        stats.missing_comment_id_rows += 1
                        continue
                    if not subreddit:
                        stats.missing_subreddit_rows += 1
                        continue

                    created_raw = row.get("created_utc")
                    if created_raw is None:
                        stats.missing_created_utc_rows += 1
                        continue
                    created_ts = int(created_raw)

                    if comment_id in seen_comment_ids:
                        stats.duplicate_comment_rows += 1
                        continue
                    seen_comment_ids.add(comment_id)

                    stats.min_created_ts = (
                        created_ts if stats.min_created_ts is None else min(stats.min_created_ts, created_ts)
                    )
                    stats.max_created_ts = (
                        created_ts if stats.max_created_ts is None else max(stats.max_created_ts, created_ts)
                    )

                    score_value = row.get("score")
                    score = int(score_value) if score_value is not None else ""

                    writer.writerow(
                        {
                            "user_id": user_id,
                            "author": author,
                            "comment_id": comment_id,
                            "created_utc": created_ts,
                            "created_at_utc": format_iso_z_from_ts(created_ts),
                            "date_utc": format_date_utc_from_ts(created_ts),
                            "subreddit": subreddit,
                            "parent_id": parent_id,
                            "link_id": link_id,
                            "score": score,
                            "body": body,
                            "source_batch_file": path.name,
                        }
                    )
                    stats.total_rows_written += 1
            except json.JSONDecodeError:
                stats.malformed_json_rows += 1

    summary = {
        "input_root": str(input_root),
        "total_batch_files": len(batch_files),
        "output_csv": str(out_csv),
        "total_rows_scanned": stats.total_rows_scanned,
        "total_rows_written": stats.total_rows_written,
        "malformed_json_rows": stats.malformed_json_rows,
        "missing_user_id_rows": stats.missing_user_id_rows,
        "missing_author_rows": stats.missing_author_rows,
        "missing_comment_id_rows": stats.missing_comment_id_rows,
        "missing_created_utc_rows": stats.missing_created_utc_rows,
        "missing_subreddit_rows": stats.missing_subreddit_rows,
        "duplicate_comment_rows": stats.duplicate_comment_rows,
        "min_created_utc": format_iso_z_from_ts(stats.min_created_ts) if stats.min_created_ts is not None else "",
        "max_created_utc": format_iso_z_from_ts(stats.max_created_ts) if stats.max_created_ts is not None else "",
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Clean comments CSV written to: {out_csv.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")
    print(f"Total cleaned rows: {stats.total_rows_written}")


if __name__ == "__main__":
    main()
