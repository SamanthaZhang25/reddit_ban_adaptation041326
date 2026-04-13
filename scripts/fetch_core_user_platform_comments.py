import argparse
import csv
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import requests
import yaml
from tqdm import tqdm


UTC = timezone.utc
ISO_Z_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

DEFAULT_CONFIG = "config/subreddit_preban_2020_greatban.yaml"
DEFAULT_INPUT = "02_users/core_users_v2.csv"
DEFAULT_RAW_ROOT = "00_raw_data/user_comments"
DEFAULT_LOG_ROOT = "logs/user_comments"
DEFAULT_SUMMARY = "04_outputs/diagnostics/user_comment_fetch_summary.json"
DEFAULT_PLATFORM_START = "2020-03-29T00:00:00Z"
DEFAULT_PLATFORM_END = "2020-09-29T00:00:00Z"


@dataclass(frozen=True)
class FetchConfig:
    base_url: str
    headers: Dict[str, str]
    timeout_seconds: int
    max_retries: int
    backoff_max_seconds: int
    limit: str
    sleep_seconds: float
    fields: List[str]


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    author: str
    total_preban_comments_target: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch platform-wide comments for core users using the Arctic Shift comments search endpoint."
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help="Path to YAML config.",
    )
    parser.add_argument(
        "--input",
        default=DEFAULT_INPUT,
        help="Input core users CSV path.",
    )
    parser.add_argument(
        "--raw-root",
        default=DEFAULT_RAW_ROOT,
        help="Output directory for raw batch JSONL files.",
    )
    parser.add_argument(
        "--log-root",
        default=DEFAULT_LOG_ROOT,
        help="Directory for batch and failure logs.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_SUMMARY,
        help="Summary JSON output path.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Number of users per output batch file.",
    )
    parser.add_argument(
        "--start-batch",
        type=int,
        default=1,
        help="1-based batch number to start from.",
    )
    parser.add_argument(
        "--end-batch",
        type=int,
        default=None,
        help="Optional 1-based batch number to stop at.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Refetch selected batches even if output files already exist.",
    )
    parser.add_argument(
        "--start",
        default=DEFAULT_PLATFORM_START,
        help="Inclusive UTC start for platform-wide user comment extraction.",
    )
    parser.add_argument(
        "--end",
        default=DEFAULT_PLATFORM_END,
        help="Exclusive UTC end for platform-wide user comment extraction.",
    )
    parser.add_argument(
        "--skip-obvious-bots",
        action="store_true",
        help="Skip obvious bot/system-style usernames during extraction.",
    )
    parser.add_argument(
        "--sort-users",
        choices=["input", "least_active_first", "most_active_first"],
        default="least_active_first",
        help="Ordering strategy before batching.",
    )
    return parser.parse_args()


def parse_iso_z(value: str) -> datetime:
    return datetime.strptime(value, ISO_Z_FORMAT).replace(tzinfo=UTC)


def format_iso_z(value: datetime) -> str:
    return value.astimezone(UTC).strftime(ISO_Z_FORMAT)


def epoch_to_iso_z(value: Optional[int]) -> Optional[str]:
    if value is None:
        return None
    return format_iso_z(datetime.fromtimestamp(value, tz=UTC))


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def load_config(path: Path) -> FetchConfig:
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)

    io_cfg = raw["io"]
    fetch_cfg = raw.get("fetch", {})
    limit_raw = io_cfg.get("limit", "auto")
    limit = "auto" if str(limit_raw).lower() == "auto" else str(int(limit_raw))

    return FetchConfig(
        base_url=raw["data_source"]["base_url"],
        headers=raw["data_source"].get("headers", {}),
        timeout_seconds=int(io_cfg.get("timeout_seconds", 60)),
        max_retries=int(io_cfg.get("max_retries", 6)),
        backoff_max_seconds=int(io_cfg.get("backoff_max_seconds", 30)),
        limit=limit,
        sleep_seconds=float(io_cfg.get("sleep_seconds", 1.0)),
        fields=list(fetch_cfg.get("fields", [])),
    )


def safe_get(cfg: FetchConfig, params: Dict[str, str]) -> requests.Response:
    last_error: Optional[Exception] = None
    for attempt in range(cfg.max_retries):
        try:
            response = requests.get(
                cfg.base_url,
                params=params,
                headers=cfg.headers,
                timeout=cfg.timeout_seconds,
            )
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
            if attempt == cfg.max_retries - 1:
                break
            time.sleep(min(2 ** attempt, cfg.backoff_max_seconds))
    raise RuntimeError(
        f"HTTP request failed after {cfg.max_retries} retries. Last error: {last_error}"
    )


def is_obvious_bot(author: str) -> bool:
    lowered = author.lower()
    return (
        lowered == "automoderator"
        or "bot" in lowered
        or lowered.endswith("scores")
        or lowered.endswith("downloader")
    )


def load_users(path: Path, skip_obvious_bots: bool, sort_users: str) -> List[UserRecord]:
    if not path.exists():
        raise FileNotFoundError(f"Core users file not found: {path}")

    users: List[UserRecord] = []
    seen = set()
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        required = {"user_id", "author", "total_preban_comments_target"}
        missing = required.difference(reader.fieldnames)
        if missing:
            raise ValueError(f"CSV missing required columns: {sorted(missing)}")

        for row in reader:
            user_id = str(row.get("user_id", "")).strip()
            author = str(row.get("author", "")).strip()
            total_comments = int(row.get("total_preban_comments_target", "0"))
            if not user_id or not author:
                continue
            if skip_obvious_bots and is_obvious_bot(author):
                continue
            key = (user_id, author)
            if key in seen:
                continue
            seen.add(key)
            users.append(
                UserRecord(
                    user_id=user_id,
                    author=author,
                    total_preban_comments_target=total_comments,
                )
            )
    if sort_users == "least_active_first":
        users.sort(key=lambda row: (row.total_preban_comments_target, row.author.lower(), row.user_id))
    elif sort_users == "most_active_first":
        users.sort(key=lambda row: (-row.total_preban_comments_target, row.author.lower(), row.user_id))
    return users


def chunked(records: List[UserRecord], batch_size: int) -> Iterable[List[UserRecord]]:
    for idx in range(0, len(records), batch_size):
        yield records[idx : idx + batch_size]


def append_jsonl(path: Path, row: Dict[str, object]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n")


def batch_output_path(raw_root: Path, batch_number: int) -> Path:
    return raw_root / f"core_users_v2_batch_{batch_number:05d}.jsonl"


def batch_tmp_path(raw_root: Path, batch_number: int) -> Path:
    return raw_root / f"core_users_v2_batch_{batch_number:05d}.jsonl.tmp"


def should_skip(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


def build_params(cfg: FetchConfig, author: str, after_dt: datetime, before_dt: datetime) -> Dict[str, str]:
    params = {
        "author": author,
        "after": format_iso_z(after_dt),
        "before": format_iso_z(before_dt),
        "limit": cfg.limit,
        "sort": "asc",
    }
    if cfg.fields:
        params["fields"] = ",".join(cfg.fields)
    return params


def fetch_one_user(
    cfg: FetchConfig,
    user: UserRecord,
    start_utc: datetime,
    end_utc: datetime,
    output_handle,
    failures_log: Path,
) -> Dict[str, object]:
    after_dt = start_utc
    before_dt = end_utc
    rows_written = 0
    requests_made = 0
    min_created_utc: Optional[int] = None
    max_created_utc: Optional[int] = None

    while True:
        params = build_params(cfg, user.author, after_dt, before_dt)
        started = time.time()
        response = safe_get(cfg, params)
        elapsed = round(time.time() - started, 4)
        requests_made += 1

        payload = response.json()
        data = payload.get("data", [])
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected response structure for author={user.author}")

        if not data:
            break

        created_values: List[int] = []
        for row in data:
            if row.get("created_utc") is None:
                append_jsonl(
                    failures_log,
                    {
                        "stage": "missing_created_utc",
                        "user_id": user.user_id,
                        "author": user.author,
                        "requests_made": requests_made,
                        "elapsed_seconds": elapsed,
                    },
                )
                continue
            created_values.append(int(row["created_utc"]))
            enriched = dict(row)
            enriched["source_user_id"] = user.user_id
            enriched["source_query_author"] = user.author
            output_handle.write(json.dumps(enriched, ensure_ascii=False) + "\n")
            rows_written += 1

        if not created_values:
            break

        batch_min = min(created_values)
        batch_max = max(created_values)
        min_created_utc = batch_min if min_created_utc is None else min(min_created_utc, batch_min)
        max_created_utc = batch_max if max_created_utc is None else max(max_created_utc, batch_max)

        next_after = datetime.fromtimestamp(batch_max, tz=UTC)
        if next_after <= after_dt:
            next_after = after_dt + timedelta(seconds=1)
        after_dt = next_after
        time.sleep(cfg.sleep_seconds)

    return {
        "user_id": user.user_id,
        "author": user.author,
        "total_preban_comments_target": user.total_preban_comments_target,
        "rows_written": rows_written,
        "requests_made": requests_made,
        "min_created_utc": epoch_to_iso_z(min_created_utc),
        "max_created_utc": epoch_to_iso_z(max_created_utc),
        "status": "completed" if rows_written > 0 else "empty_result",
    }


def main() -> None:
    args = parse_args()
    if args.batch_size < 1:
        raise ValueError("--batch-size must be at least 1.")
    if args.start_batch < 1:
        raise ValueError("--start-batch must be at least 1.")
    if args.end_batch is not None and args.end_batch < args.start_batch:
        raise ValueError("--end-batch must be >= --start-batch.")

    cfg = load_config(Path(args.config))
    platform_start = parse_iso_z(args.start)
    platform_end = parse_iso_z(args.end)
    if platform_end <= platform_start:
        raise ValueError("--end must be after --start.")
    users = load_users(
        Path(args.input),
        skip_obvious_bots=args.skip_obvious_bots,
        sort_users=args.sort_users,
    )

    raw_root = Path(args.raw_root)
    log_root = Path(args.log_root)
    out_summary = Path(args.out_summary)
    ensure_dir(raw_root)
    ensure_dir(log_root)
    ensure_parent(out_summary)

    batches_log = log_root / "fetch_batches.jsonl"
    failures_log = log_root / "fetch_failures.jsonl"

    all_batches = list(chunked(users, args.batch_size))
    selected_batch_end = args.end_batch if args.end_batch is not None else len(all_batches)

    batch_results: List[Dict[str, object]] = []
    total_users_processed = 0
    total_comment_rows = 0
    total_empty_users = 0
    total_failed_users = 0

    batch_iter = range(args.start_batch, selected_batch_end + 1)
    for batch_number in tqdm(batch_iter, desc="Fetching user comment batches", unit="batch", dynamic_ncols=True):
        batch_users = all_batches[batch_number - 1]
        output_path = batch_output_path(raw_root, batch_number)
        tmp_path = batch_tmp_path(raw_root, batch_number)

        if args.overwrite:
            for path in (output_path, tmp_path):
                if path.exists():
                    path.unlink()

        if should_skip(output_path):
            append_jsonl(
                batches_log,
                {
                    "stage": "skipped_existing_batch",
                    "batch_number": batch_number,
                    "output_file": str(output_path),
                    "users_in_batch": len(batch_users),
                },
            )
            batch_results.append(
                {
                    "batch_number": batch_number,
                    "status": "skipped_existing",
                    "users_in_batch": len(batch_users),
                    "output_file": str(output_path),
                }
            )
            continue

        batch_comment_rows = 0
        batch_empty_users = 0
        batch_failed_users = 0
        user_results: List[Dict[str, object]] = []

        with tmp_path.open("w", encoding="utf-8") as output_handle:
            for user in tqdm(batch_users, desc=f"Batch {batch_number:05d}", unit="user", leave=False, dynamic_ncols=True):
                tqdm.write(
                    f"[batch {batch_number:05d}] fetching author={user.author} "
                    f"user_id={user.user_id} total_comments={user.total_preban_comments_target}"
                )
                try:
                    result = fetch_one_user(
                        cfg,
                        user,
                        start_utc=platform_start,
                        end_utc=platform_end,
                        output_handle=output_handle,
                        failures_log=failures_log,
                    )
                except Exception as exc:
                    batch_failed_users += 1
                    total_failed_users += 1
                    append_jsonl(
                        failures_log,
                        {
                            "stage": "user_fetch_failed",
                            "batch_number": batch_number,
                            "user_id": user.user_id,
                            "author": user.author,
                            "error": str(exc),
                        },
                    )
                    continue

                user_results.append(result)
                total_users_processed += 1
                batch_comment_rows += int(result["rows_written"])
                total_comment_rows += int(result["rows_written"])
                if result["status"] == "empty_result":
                    batch_empty_users += 1
                    total_empty_users += 1

        tmp_path.replace(output_path)

        batch_summary = {
            "stage": "completed_batch",
            "batch_number": batch_number,
            "users_in_batch": len(batch_users),
            "users_processed": len(user_results),
            "empty_result_users": batch_empty_users,
            "failed_users": batch_failed_users,
            "comment_rows_written": batch_comment_rows,
            "output_file": str(output_path),
        }
        append_jsonl(batches_log, batch_summary)
        batch_results.append(batch_summary)

    summary = {
        "input_core_users_csv": args.input,
        "raw_root": str(raw_root),
        "log_root": str(log_root),
        "window_start_utc": format_iso_z(platform_start),
        "window_end_utc": format_iso_z(platform_end),
        "batch_size": args.batch_size,
        "start_batch": args.start_batch,
        "end_batch": selected_batch_end,
        "total_users_available": len(users),
        "total_users_processed": total_users_processed,
        "total_comment_rows_written": total_comment_rows,
        "total_empty_result_users": total_empty_users,
        "total_failed_users": total_failed_users,
        "skip_obvious_bots": args.skip_obvious_bots,
        "sort_users": args.sort_users,
        "batch_results": batch_results,
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"Batch outputs written under: {raw_root.resolve()}")
    print(f"Batch log: {batches_log.resolve()}")
    print(f"Failure log: {failures_log.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")


if __name__ == "__main__":
    main()
