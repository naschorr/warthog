"""Tests for timestamped replay filename parsing."""

from datetime import datetime
from pathlib import Path

import pytest

from src.replay_data_grabber.models import Replay
from src.replay_data_grabber.services import replay_parser_service
from src.replay_data_grabber.services.replay_parser_service import ReplayParserService


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("#2026.03.20 00.47.16.wrpl", datetime(2026, 3, 20, 0, 47, 16)),
        ("2026.06.06 14.23.57 nuke.wrpl", datetime(2026, 6, 6, 14, 23, 57)),
        (
            "2026.08.05 19.04.59 nuke in flight.wrpl",
            datetime(2026, 8, 5, 19, 4, 59),
        ),
    ],
)
def test_replay_end_time_accepts_timestamped_filenames_with_suffix(
    filename: str, expected: datetime
) -> None:
    assert (
        ReplayParserService._get_replay_end_time_from_filename(Path(filename))
        == expected
    )


def test_replay_end_time_rejects_non_timestamp_filename() -> None:
    with pytest.raises(ValueError, match="does not start with a timestamp"):
        ReplayParserService._get_replay_end_time_from_filename(Path("battle.wrpl"))


def test_replay_file_parser_populates_player_movement(
    tmp_path: Path, monkeypatch
) -> None:
    replay_path = tmp_path / "#2026.03.20 00.47.16.wrpl"
    replay_path.write_bytes(b"replay")
    replay = Replay()
    parser = object.__new__(ReplayParserService)
    monkeypatch.setattr(parser, "load_replay", lambda _: b"replay")
    monkeypatch.setattr(parser, "parse_replay_data", lambda _: replay)
    calls = []

    def populate_movement(path: Path, parsed_replay: Replay) -> None:
        calls.append((path, parsed_replay))

    monkeypatch.setattr(
        replay_parser_service,
        "populate_player_movement",
        populate_movement,
    )

    parsed = parser.parse_replay_file(replay_path)

    assert parsed is replay
    assert calls == [(replay_path, replay)]
