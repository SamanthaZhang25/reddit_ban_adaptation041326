# Panel variable description

File: `03_panel/user_day_panel_20200329_20200929.csv`

Unit of observation: one user-day for a `core_users_v2` user.

Time coverage: `2020-03-29` to `2020-09-28`, with ban date centered at `2020-06-29`.

Variables:

- `user_id`: Reddit user identifier based on `author_fullname`.
- `author`: Reddit username string observed in the cleaned comment data.
- `date_utc`: Calendar date in UTC for the user-day.
- `days_since_ban`: Number of days relative to the June 29, 2020 ban date. Negative values are pre-ban; positive values are post-ban.
- `total_comments`: Total number of comments made by the user on that UTC date across Reddit during the platform-wide analysis window.
- `total_score`: Sum of Reddit comment scores for that user-day.
- `mean_score`: Average Reddit comment score for that user-day, calculated as `total_score / total_comments`.
- `n_distinct_subreddits`: Number of distinct subreddits in which the user commented on that date.
- `target_subreddit_comments`: Number of comments on that date posted in the treated subreddits.
- `non_target_comments`: Number of comments on that date posted outside the treated subreddits.

Notes:

- The panel is built from cleaned platform-wide comments for `core_users_v2` users only.
- The platform-wide extraction window is `2020-03-29T00:00:00Z` to `2020-09-29T00:00:00Z`.
- The treated-subreddit user-identification window is `2019-11-01T00:00:00Z` to `2020-04-10T00:00:00Z`.
