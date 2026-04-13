# Candidate User Activity Scoring (4-Point Scheme)

This document defines the current activity scoring rule for candidate users in the pre-ban target-subreddit dataset.

## Purpose

The goal is to assign each candidate user a simple, interpretable activity score before defining core-user subsets.

This is designed to:

- keep the logic transparent
- make discussion with collaborators easier
- allow core-user definitions to vary by threshold without changing the upstream pipeline

## Input Dataset

The score is computed from `02_users/candidate_users.csv`.

Available fields used:

- `total_preban_comments_target`
- `active_months_target`
- `n_distinct_target_subreddits`

## 4-Point Activity Score

Each candidate user receives 1 point for each rule satisfied:

1. `total_preban_comments_target >= 5`
2. `total_preban_comments_target >= 20`
3. `active_months_target >= 2`
4. `n_distinct_target_subreddits >= 2`

Therefore:

- minimum score = `0`
- maximum score = `4`

## Interpretation

- `0-1`: low activity
- `2`: medium activity
- `3`: high activity
- `4`: very high activity

## Core User Versions

Two core-user versions are derived from the score:

- `core_user_v1`: `activity_score >= 2`
- `core_user_v2`: `activity_score >= 3`

This makes threshold adjustment straightforward:

- if a stricter or looser definition is needed later, only the cutoff values need to change
- the scoring logic itself can remain stable

## Notes

- This scheme intentionally favors simple and reproducible rules over complex weighting
- comment volume receives two points because intensity of participation is substantively important
- persistence and breadth each receive one point
