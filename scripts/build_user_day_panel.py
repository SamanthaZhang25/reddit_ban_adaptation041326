import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Tuple


UTC = timezone.utc
BAN_DATE = datetime(2020, 6, 29, 0, 0, 0, tzinfo=UTC)

DEFAULT_INPUT = "01_clean_data/platform_comments_20200329_20200929.csv"
DEFAULT_OUT_PANEL = "03_panel/user_day_panel.csv"
DEFAULT_OUT_SUMMARY = "04_outputs/diagnostics/user_day_panel_summary.json"

TARGET_SUBREDDITS = {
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
}


@dataclass
class PanelAgg:
    user_id: str
    author: str
    date_utc: str
    total_comments: int = 0
    total_score: int = 0
    n_distinct_subreddits_set: object = None
    target_subreddit_comments: int = 0
    non_target_comments: int = 0

    def __post_init__(self) -> None:
        if self.n_distinct_subreddits_set is None:
            self.n_distinct_subreddits_set = set()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a user-day panel from cleaned platform-wide comments."
    )
    parser.add_argument(
        "--input",
        default=DEFAULT_INPUT,
        help="Clean platform comments CSV input path.",
    )
    parser.add_argument(
        "--out-panel",
        default=DEFAULT_OUT_PANEL,
        help="User-day panel CSV output path.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_OUT_SUMMARY,
        help="Panel summary JSON output path.",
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


def parse_date_utc(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)


def main() -> None:
    args = parse_args()

    input_path = Path(args.input)
    out_panel = Path(args.out_panel)
    out_summary = Path(args.out_summary)
    validate_outputs((out_panel, out_summary), overwrite=args.overwrite)

    if not input_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    panel_aggs: Dict[Tuple[str, str], PanelAgg] = {}
    total_rows_scanned = 0
    global_min_date: str = ""
    global_max_date: str = ""

    with input_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"Input CSV has no header: {input_path}")

        required = {
            "user_id",
            "author",
            "date_utc",
            "subreddit",
            "score",
        }
        missing = required.difference(reader.fieldnames)
        if missing:
            raise ValueError(f"Input CSV missing required columns: {sorted(missing)}")

        for row in reader:
            total_rows_scanned += 1

            user_id = str(row.get("user_id", "")).strip()
            author = str(row.get("author", "")).strip()
            date_utc = str(row.get("date_utc", "")).strip()
            subreddit = str(row.get("subreddit", "")).strip()
            score_raw = row.get("score", "")
            score = int(score_raw) if str(score_raw).strip() != "" else 0

            if not global_min_date or date_utc < global_min_date:
                global_min_date = date_utc
            if not global_max_date or date_utc > global_max_date:
                global_max_date = date_utc

            key = (user_id, date_utc)
            agg = panel_aggs.get(key)
            if agg is None:
                agg = PanelAgg(user_id=user_id, author=author, date_utc=date_utc)
                panel_aggs[key] = agg

            agg.total_comments += 1
            agg.total_score += score
            agg.n_distinct_subreddits_set.add(subreddit)
            if subreddit.lower() in TARGET_SUBREDDITS:
                agg.target_subreddit_comments += 1
            else:
                agg.non_target_comments += 1

    ensure_parent(out_panel)
    ensure_parent(out_summary)

    rows = sorted(panel_aggs.values(), key=lambda row: (row.user_id, row.date_utc))
    with out_panel.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "user_id",
                "author",
                "date_utc",
                "days_since_ban",
                "total_comments",
                "total_score",
                "mean_score",
                "n_distinct_subreddits",
                "target_subreddit_comments",
                "non_target_comments",
            ],
        )
        writer.writeheader()
        for row in rows:
            day_dt = parse_date_utc(row.date_utc)
            days_since_ban = (day_dt - BAN_DATE).days
            mean_score = row.total_score / row.total_comments if row.total_comments > 0 else 0.0
            writer.writerow(
                {
                    "user_id": row.user_id,
                    "author": row.author,
                    "date_utc": row.date_utc,
                    "days_since_ban": days_since_ban,
                    "total_comments": row.total_comments,
                    "total_score": row.total_score,
                    "mean_score": f"{mean_score:.6f}",
                    "n_distinct_subreddits": len(row.n_distinct_subreddits_set),
                    "target_subreddit_comments": row.target_subreddit_comments,
                    "non_target_comments": row.non_target_comments,
                }
            )

    summary = {
        "input_clean_comments_csv": str(input_path),
        "output_panel_csv": str(out_panel),
        "ban_date_utc": BAN_DATE.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_comment_rows_scanned": total_rows_scanned,
        "total_user_day_rows": len(rows),
        "total_unique_users": len({row.user_id for row in rows}),
        "min_panel_date": global_min_date,
        "max_panel_date": global_max_date,
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"User-day panel written to: {out_panel.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")
    print(f"Total user-day rows: {len(rows)}")


if __name__ == "__main__":
    main()
