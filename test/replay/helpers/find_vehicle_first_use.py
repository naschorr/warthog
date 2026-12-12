#!/usr/bin/env python3
"""Find the oldest parsed replay where its author had a vehicle in their lineup.

Usage:
    python test/replay/helpers/find_vehicle_first_use.py iar_81c_db_605 --author-id 19608329

The scan reads parsed replay JSON only and never treats another player's lineup as
proof of the replay author's vehicle ownership.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ReplayMatch:
    """A parsed replay whose author's lineup contains the requested vehicle."""

    start_time: datetime
    path: Path
    author: dict[str, Any]
    lineup: tuple[str, ...]


def _utc_sort_key(value: datetime) -> datetime:
    """Normalize replay timestamps for chronological sorting (naive values are UTC)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def find_oldest_match(
    replay_dir: Path,
    vehicle_id: str,
    cutoff: date,
    *,
    author_id: str | None = None,
    author_name: str | None = None,
) -> ReplayMatch | None:
    """Return the oldest matching replay on/after cutoff, inspecting author.lineup only."""
    candidates: list[tuple[datetime, Path, dict[str, Any]]] = []
    for path in replay_dir.glob("replay_*.json"):
        try:
            replay = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(replay, dict):
                raise TypeError("replay JSON root is not an object")
            start_time = datetime.fromisoformat(replay["start_time"])
            if start_time.date() < cutoff:
                continue
            candidates.append((start_time, path, replay))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            print(f"Warning: skipping {path.name}: {exc}", file=sys.stderr)

    # Process newest to oldest as requested; retain each match so the final one is oldest.
    candidates.sort(key=lambda item: (_utc_sort_key(item[0]), item[1].name), reverse=True)
    oldest: ReplayMatch | None = None
    for start_time, path, replay in candidates:
        author = replay.get("author")
        if not isinstance(author, dict):
            continue
        if author_id is not None and str(author.get("user_id", "")) != str(author_id):
            continue
        if author_name is not None and str(author.get("username", "")).casefold() != author_name.casefold():
            continue
        lineup_value = author.get("lineup", [])
        if not isinstance(lineup_value, list):
            continue
        lineup = tuple(item for item in lineup_value if isinstance(item, str))
        if vehicle_id in lineup:
            oldest = ReplayMatch(start_time, path, author, lineup)

    return oldest


def get_repo_root() -> Path:
    """Return repository root based on this helper's location."""
    return Path(__file__).resolve().parents[3]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find the oldest parsed replay where the replay author's lineup contains a vehicle."
    )
    parser.add_argument("vehicle_id", help="Exact vehicle internal name to search for")
    parser.add_argument(
        "--replay-dir",
        type=Path,
        default=get_repo_root() / "output" / "replays",
        help="Directory containing parsed replay_*.json files (default: output/replays)",
    )
    parser.add_argument(
        "--cutoff",
        type=date.fromisoformat,
        default=date(2026, 8, 1),
        help="Inclusive earliest replay date in YYYY-MM-DD form (default: 2026-08-01)",
    )
    parser.add_argument("--author-id", help="Only match this replay-author user ID")
    parser.add_argument("--author", dest="author_name", help="Only match this replay-author username")
    args = parser.parse_args()

    if not args.replay_dir.is_dir():
        parser.error(f"replay directory does not exist: {args.replay_dir}")

    match = find_oldest_match(
        args.replay_dir,
        args.vehicle_id,
        args.cutoff,
        author_id=args.author_id,
        author_name=args.author_name,
    )
    if match is None:
        print(f"No author-lineup match for {args.vehicle_id!r} on/after {args.cutoff}.")
        return 1

    author_name = match.author.get("username", "?")
    author_id = match.author.get("user_id", "?")
    print(f"Oldest matching replay: {match.path}")
    print(f"Start: {match.start_time.isoformat()}")
    print(f"Author: {author_name} (user_id={author_id})")
    print(f"Country: {match.author.get('country', '?')}")
    print(f"Author lineup: {', '.join(match.lineup)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
