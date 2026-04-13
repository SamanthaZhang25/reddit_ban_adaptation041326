# Advisor method summary

This note reflects the current implemented workflow and preserves the existing research design.

Data collected:

- Pre-ban treated-subreddit comments for 15 treated subreddits using the official KPI tooling.
- Treated-subreddit user-identification window: `2019-11-01T00:00:00Z` to `2020-04-10T00:00:00Z`.
- Platform-wide comment extraction window for core users: `2020-03-29T00:00:00Z` to `2020-09-29T00:00:00Z`.

User identifier:

- `author_fullname` is used as `user_id`.

Candidate users:

- Candidate users are all accounts with at least one pre-ban comment in a treated subreddit.
- Current available scored candidate file: `02_users/candidate_users_scored.csv`.
- Candidate user count in the scored file: `194,594`.

Core users:

- Activity score is the existing 4-point rule:
  - `+1` if `total_preban_comments_target >= 5`
  - `+1` if `total_preban_comments_target >= 20`
  - `+1` if `active_months_target >= 2`
  - `+1` if `n_distinct_target_subreddits >= 2`
- `core_users_v1` is defined as `activity_score >= 2`.
- `core_users_v2` is defined as `activity_score >= 3`.
- Current working sample is `core_users_v2`.

Current counts:

- `core_users_v1`: `69,495`
- `core_users_v2`: `35,955`
- Completed user-day panel rows: `2,160,423`
- Unique users appearing in the completed panel: `30,749`

Completed panel:

- File: `03_panel/user_day_panel_20200329_20200929.csv`
- Unit of observation: user-day for `core_users_v2` users.
- The full panel exists locally but is too large for direct email attachment.
