# Reddit Ban Adaptation Pipeline: Structure and Usage

## Overview

This project currently implements the following workflow:

1. collect pre-ban treated-subreddit comment data
2. extract the candidate user pool
3. validate the subreddit-level source data
4. assign activity scores to candidate users
5. derive core-user samples
6. extract platform-wide comments for the selected core users
7. clean the platform-wide comment data
8. build a user-day panel

The current working setup uses:

- treated-subreddit user identification window: `2019-11-01` to `2020-04-10`
- platform-wide user comment window: `2020-03-29` to `2020-09-29`
- current working core-user sample: `core_users_v2`

## Directory Structure

### `config/`

- `subreddit_preban_2020_greatban.yaml`
  - stores API endpoint settings, retry settings, and default field selections
  - originally used for the pre-ban subreddit extraction setup
  - currently still used for API connection settings

### `scripts/`

Main active scripts:

- `extract_candidate_users.py`
- `validate_subreddit_dataset.py`
- `identify_core_users.py`
- `export_core_user_ids.py`
- `fetch_core_user_platform_comments.py`
- `validate_user_comment_batches.py`
- `clean_comments.py`
- `build_user_day_panel.py`

Legacy / diagnostic / older-route scripts may still exist in the folder but are not part of the current main pipeline.

### `00_raw_data/`

- `Subreddit_preban_comments_data-tool/`
  - KPI tool exported pre-ban treated-subreddit raw comment JSONL files
- `user_comments_20200329_20200929/`
  - raw batch JSONL files for platform-wide comments of `core_users_v2`

### `01_clean_data/`

- cleaned platform-wide comment-level dataset

### `02_users/`

- candidate-user outputs
- scored candidate-user outputs
- core-user outputs
- exported user-id lists

### `03_panel/`

- final user-day panel outputs

### `04_outputs/diagnostics/`

- all validation, summary, and diagnostic outputs

### `05_docs/`

- workflow documentation
- activity scoring note
- advisor update materials

### `logs/`

- runtime logs for platform-wide user comment extraction

## Main Pipeline Files

### 1. Candidate User Extraction

Script:

- `scripts/extract_candidate_users.py`

Purpose:

- reads the KPI pre-ban treated-subreddit comment dataset
- extracts unique users using `author_fullname` as `user_id`
- constructs the broad candidate user pool

Input:

- `00_raw_data/Subreddit_preban_comments_data-tool/*.jsonl`

Main output:

- `02_users/candidate_users.csv`

Diagnostic outputs:

- `04_outputs/diagnostics/candidate_user_summary.json`
- `04_outputs/diagnostics/candidate_users_per_subreddit.csv`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/extract_candidate_users.py --overwrite
```

Notes:

- `user_id` is defined as `author_fullname`
- rows with missing `author_fullname` are excluded from the candidate-user pool and counted separately

### 2. Treated-Subreddit Dataset Validation

Script:

- `scripts/validate_subreddit_dataset.py`

Purpose:

- validates completeness and coverage of the KPI pre-ban treated-subreddit dataset
- checks file-level counts, field completeness, and day-level coverage

Input:

- `00_raw_data/Subreddit_preban_comments_data-tool/*.jsonl`

Outputs:

- `04_outputs/diagnostics/subreddit_dataset_file_summary.csv`
- `04_outputs/diagnostics/subreddit_dataset_day_counts.csv`
- `04_outputs/diagnostics/subreddit_dataset_coverage_summary.csv`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/validate_subreddit_dataset.py --overwrite
```

### 3. Activity Scoring and Core Users

Script:

- `scripts/identify_core_users.py`

Purpose:

- reads `candidate_users.csv`
- assigns a 4-point activity score
- outputs scored candidate users
- creates `core_users_v1` and `core_users_v2`

Input:

- `02_users/candidate_users.csv`

Outputs:

- `02_users/candidate_users_scored.csv`
- `02_users/core_users_v1.csv`
- `02_users/core_users_v2.csv`
- `04_outputs/diagnostics/core_user_summary.json`

Activity scoring rule:

- `+1` if `total_preban_comments_target >= 5`
- `+1` if `total_preban_comments_target >= 20`
- `+1` if `active_months_target >= 2`
- `+1` if `n_distinct_target_subreddits >= 2`

Core versions:

- `core_users_v1`: `activity_score >= 2`
- `core_users_v2`: `activity_score >= 3`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/identify_core_users.py --overwrite
```

Documentation:

- `05_docs/activity_scoring_4point.md`

### 4. Export Core User ID List

Script:

- `scripts/export_core_user_ids.py`

Purpose:

- exports a deduplicated `user_id` list from `core_users_v2.csv`

Input:

- `02_users/core_users_v2.csv`

Outputs:

- `02_users/core_users_v2_user_ids.csv`
- `04_outputs/diagnostics/core_users_v2_user_ids_summary.json`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/export_core_user_ids.py --overwrite
```

### 5. Platform-Wide Comment Extraction

Script:

- `scripts/fetch_core_user_platform_comments.py`

Purpose:

- reads `core_users_v2.csv`
- queries the comment endpoint using `author`
- fetches platform-wide comments in the analysis window
- stores raw comments in batch JSONL files

Input:

- `02_users/core_users_v2.csv`

Main outputs:

- `00_raw_data/user_comments_20200329_20200929/core_users_v2_batch_*.jsonl`

Logs and summary:

- `logs/user_comments_20200329_20200929/fetch_batches.jsonl`
- `logs/user_comments_20200329_20200929/fetch_failures.jsonl`
- `04_outputs/diagnostics/user_comment_fetch_summary_20200329_20200929.json`

Important implementation detail:

- extraction uses `author` as the query key
- each raw output row also retains:
  - `source_user_id`
  - `source_query_author`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/fetch_core_user_platform_comments.py \
  --batch-size 100 \
  --start-batch 1 \
  --sort-users least_active_first \
  --raw-root 00_raw_data/user_comments_20200329_20200929 \
  --log-root logs/user_comments_20200329_20200929 \
  --out-summary 04_outputs/diagnostics/user_comment_fetch_summary_20200329_20200929.json
```

Notes:

- platform-wide extraction window must be `2020-03-29` to `2020-09-29`
- do not reuse the earlier wrong-window platform comment outputs
- `least_active_first` is recommended because it reduces timeout risk from extremely active users

### 6. Platform Comment Batch Validation

Script:

- `scripts/validate_user_comment_batches.py`

Purpose:

- validates the raw platform-wide comment batch outputs
- checks batch completeness, field completeness, and user coverage

Input:

- `00_raw_data/user_comments_20200329_20200929/*.jsonl`

Outputs:

- `04_outputs/diagnostics/user_comment_batches_summary_20200329_20200929.csv`
- `04_outputs/diagnostics/user_comment_user_summary_20200329_20200929.csv`
- `04_outputs/diagnostics/user_comment_batches_global_summary_20200329_20200929.json`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/validate_user_comment_batches.py \
  --input-root 00_raw_data/user_comments_20200329_20200929 \
  --out-batch-summary 04_outputs/diagnostics/user_comment_batches_summary_20200329_20200929.csv \
  --out-user-summary 04_outputs/diagnostics/user_comment_user_summary_20200329_20200929.csv \
  --out-global-summary 04_outputs/diagnostics/user_comment_batches_global_summary_20200329_20200929.json \
  --overwrite
```

### 7. Clean Platform Comments

Script:

- `scripts/clean_comments.py`

Purpose:

- standardizes the raw platform-wide comment batches into a single clean comment-level dataset

Input:

- `00_raw_data/user_comments_20200329_20200929/*.jsonl`

Current output:

- `01_clean_data/platform_comments_20200329_20200929.csv`

Summary:

- `04_outputs/diagnostics/clean_comments_summary_20200329_20200929.json`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/clean_comments.py \
  --input-root 00_raw_data/user_comments_20200329_20200929 \
  --out-csv 01_clean_data/platform_comments_20200329_20200929.csv \
  --out-summary 04_outputs/diagnostics/clean_comments_summary_20200329_20200929.json \
  --overwrite
```

Current retained fields:

- `user_id`
- `author`
- `comment_id`
- `created_utc`
- `created_at_utc`
- `date_utc`
- `subreddit`
- `parent_id`
- `link_id`
- `score`
- `body`
- `source_batch_file`

Note:

- current environment does not have parquet dependencies installed, so the current clean output is CSV

### 8. Build User-Day Panel

Script:

- `scripts/build_user_day_panel.py`

Purpose:

- aggregates clean platform comments into a `user_id x date_utc` panel

Input:

- `01_clean_data/platform_comments_20200329_20200929.csv`

Outputs:

- `03_panel/user_day_panel_20200329_20200929.csv`
- `04_outputs/diagnostics/user_day_panel_summary_20200329_20200929.json`

Example usage:

```bash
PYTHONPYCACHEPREFIX=/tmp/pycache python3 scripts/build_user_day_panel.py \
  --input 01_clean_data/platform_comments_20200329_20200929.csv \
  --out-panel 03_panel/user_day_panel_20200329_20200929.csv \
  --out-summary 04_outputs/diagnostics/user_day_panel_summary_20200329_20200929.json \
  --overwrite
```

Current panel columns:

- `user_id`
- `author`
- `date_utc`
- `days_since_ban`
- `total_comments`
- `total_score`
- `mean_score`
- `n_distinct_subreddits`
- `target_subreddit_comments`
- `non_target_comments`

`days_since_ban` is calculated relative to:

- `2020-06-29`

## Recommended Execution Order

Run the main pipeline in this order:

1. `extract_candidate_users.py`
2. `validate_subreddit_dataset.py`
3. `identify_core_users.py`
4. `export_core_user_ids.py`
5. `fetch_core_user_platform_comments.py`
6. `validate_user_comment_batches.py`
7. `clean_comments.py`
8. `build_user_day_panel.py`

## Important Notes and Cautions

### Time Windows

Two different windows are currently used:

- user identification window:
  - `2019-11-01` to `2020-04-10`
- platform-wide comment analysis window:
  - `2020-03-29` to `2020-09-29`

Do not confuse these two windows.

### Candidate Users vs Core Users

- `candidate_users.csv` is the broad pre-ban treated-subreddit user pool
- `core_users_v2.csv` is the current working user sample for platform-wide extraction

### Query Key vs User ID

Platform-wide extraction uses:

- `author` for API querying

But retains:

- `source_user_id`

This distinction is important and should be preserved in downstream files.

### Missing Users in the Platform Window

Not every user in `core_users_v2.csv` will necessarily appear in the platform-wide extracted data.

Possible reasons:

- no comments during the analysis window
- endpoint returning no user-level results for that username

This is expected and should be checked using the batch-validation outputs.

### Legacy Scripts

Some older Arctic Shift scripts may still exist in `scripts/`, but they are not part of the current working pipeline.

The active pipeline is based on:

- KPI tool for pre-ban treated-subreddit data
- current comments search endpoint for platform-wide user-level extraction
