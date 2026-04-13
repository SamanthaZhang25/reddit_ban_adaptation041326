import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List


DEFAULT_INPUT = "02_users/core_users_v2.csv"
DEFAULT_OUT_IDS = "02_users/core_users_v2_user_ids.csv"
DEFAULT_OUT_SUMMARY = "04_outputs/diagnostics/core_users_v2_user_ids_summary.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export the unique user_id list from core_users_v2.csv."
    )
    parser.add_argument(
        "--input",
        default=DEFAULT_INPUT,
        help="Core users CSV input path.",
    )
    parser.add_argument(
        "--out-ids",
        default=DEFAULT_OUT_IDS,
        help="CSV output path for unique user IDs.",
    )
    parser.add_argument(
        "--out-summary",
        default=DEFAULT_OUT_SUMMARY,
        help="Summary JSON output path.",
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

    input_path = Path(args.input)
    out_ids = Path(args.out_ids)
    out_summary = Path(args.out_summary)
    validate_outputs([out_ids, out_summary], overwrite=args.overwrite)

    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    seen_user_ids = set()
    rows: List[Dict[str, str]] = []
    total_rows_scanned = 0
    duplicate_user_id_rows = 0
    missing_user_id_rows = 0

    with input_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or "user_id" not in reader.fieldnames:
            raise ValueError("Input CSV must include a user_id column.")

        has_author = "author" in reader.fieldnames
        for row in reader:
            total_rows_scanned += 1
            user_id = str(row.get("user_id", "")).strip()
            if not user_id:
                missing_user_id_rows += 1
                continue
            if user_id in seen_user_ids:
                duplicate_user_id_rows += 1
                continue
            seen_user_ids.add(user_id)
            export_row = {"user_id": user_id}
            if has_author:
                export_row["author"] = str(row.get("author", "")).strip()
            rows.append(export_row)

    rows.sort(key=lambda row: row["user_id"])

    ensure_parent(out_ids)
    ensure_parent(out_summary)

    fieldnames = ["user_id", "author"] if rows and "author" in rows[0] else ["user_id"]
    with out_ids.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "input_core_users_csv": str(input_path),
        "output_user_ids_csv": str(out_ids),
        "total_rows_scanned": total_rows_scanned,
        "unique_user_ids_exported": len(rows),
        "duplicate_user_id_rows": duplicate_user_id_rows,
        "missing_user_id_rows": missing_user_id_rows,
    }
    with out_summary.open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=True, indent=2, sort_keys=True)

    print(f"User ID list written to: {out_ids.resolve()}")
    print(f"Summary written to: {out_summary.resolve()}")
    print(f"Unique user IDs exported: {len(rows)}")


if __name__ == "__main__":
    main()
