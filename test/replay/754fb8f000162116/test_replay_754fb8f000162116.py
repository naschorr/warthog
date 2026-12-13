"""Regression test for parsed replay session 754fb8f000162116.

Scalar expectations come from the parsed results block. Battle-log event and
award truths are stored in the adjacent source-linked JSON fixture.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from common.replay_test_helpers import (
    PlayerTruth,
    ReplayBattleLogAssertions,
    ReplayMetadataAssertions,
    ReplayPlayerAssertions,
)

FIXTURE_DIR = Path(__file__).parent
WRPL_PATH = FIXTURE_DIR / "#2026.12.12 23.34.18.wrpl"
BATTLE_LOG_SOURCE_PATH = FIXTURE_DIR / "battle_log_754fb8f000162116.txt"
REPLAY_TRUTHS_PATH = FIXTURE_DIR / "battle_log_event_truths_754fb8f000162116.json"
SESSION_ID = "754fb8f000162116"
_REPLAY_TRUTH_DATA = ReplayBattleLogAssertions.load_truth_data(REPLAY_TRUTHS_PATH)

# Trusted scalar ground truth copied from the parsed results block.
_PLAYER_SCALARS = [
    ('sisyphus2', 1, 0, 0, 3),
    ('kaz535', 1, 2, 0, 4),
    ('BritishSuffer', 1, 1, 0, 3),
    ('R1zzlyD1zzly', 2, 3, 0, 2),
    ('golurkprime', 2, 3, 0, 4),
    ('андре2405', 2, 0, 0, 2),
    ('FabulousRalphy', 2, 2, 0, 5),
    ('mygo第一鼓手椎名立希', 1, 18, 1, 6),
    ('ladddbb', 2, 9, 0, 5),
    ('Shlimmi', 1, 1, 0, 4),
    ('超级大电池', 1, 3, 0, 3),
    ('伊里奇永远年轻', 1, 11, 0, 6),
    ('langit_mars27', 2, 3, 0, 5),
    ('albiekresna', 2, 2, 0, 3),
    ('A_#52', 1, 6, 0, 3),
    ('ANODEPAVO6950', 2, 1, 3, 5),
    ('javieraranguren4', 2, 7, 1, 6),
    ('fjjrefk', 2, 2, 0, 5),
    ('CarolRexman#1', 2, 0, 0, 4),
    ('cj00907', 1, 0, 0, 3),
    ('starshot107', 1, 3, 0, 2),
    ('TitanAT-AT', 1, 4, 1, 6),
    ('rocketboy2014200', 1, 11, 2, 4),
    ('Darkyinyang42', 2, 2, 0, 2),
    ('Crazyman7777', 2, 2, 0, 5),
    ('Arbiter15488', 1, 0, 0, 2),
    ('Ranol', 2, 3, 4, 6),
    ('Re 木星延迟高', 1, 0, 0, 3),
    ('张雪峰老帅', 2, 3, 0, 3),
    ('darkswat', 1, 0, 0, 1),
    ('Playerjp39n', 1, 0, 0, 1),
    ('Shadow#1369', 2, 2, 0, 2),
]

PLAYERS: list[PlayerTruth] = ReplayBattleLogAssertions.build_players(
    _PLAYER_SCALARS, "Ranol", _REPLAY_TRUTH_DATA
)


class TestMetadata(ReplayMetadataAssertions, ReplayBattleLogAssertions):
    SESSION_ID = SESSION_ID
    PLAYERS = PLAYERS
    BATTLE_LOG_PATH = BATTLE_LOG_SOURCE_PATH
    REPLAY_TRUTH_DATA = _REPLAY_TRUTH_DATA


@pytest.mark.parametrize("truth", PLAYERS, ids=lambda truth: truth.username)
class TestAllPlayers(ReplayPlayerAssertions):
    pass
