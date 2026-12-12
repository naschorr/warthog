"""Regression test for parsed replay session 598561a2001484e6.

Scalar expectations come from the parsed results block. Battle-log event and
award expectations are stored in the adjacent truth fixture.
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
WRPL_PATH = FIXTURE_DIR / "#2026.12.09 23.23.12.wrpl"
BATTLE_LOG_PATH = FIXTURE_DIR / "battle_log_598561a2001484e6.txt"
REPLAY_TRUTHS_PATH = FIXTURE_DIR / "battle_log_event_truths_598561a2001484e6.json"
SESSION_ID = "598561a2001484e6"
_REPLAY_TRUTH_DATA = ReplayBattleLogAssertions.load_truth_data(REPLAY_TRUTHS_PATH)

# Trusted scalar results copied from the parsed results block.
_PLAYER_SCALARS = [
    ("NarotoooZomaki", 2, 3, 0, 1),
    ("давай в ангар", 1, 1, 0, 1),
    ("Dreck525", 1, 7, 0, 1),
    ("vnp", 2, 0, 1, 2),
    ("TwemBo", 1, 0, 2, 2),
    ("ShadowOfSun", 2, 2, 0, 3),
    ("selvixRL", 1, 2, 0, 3),
    ("DC_Arellano", 1, 0, 0, 2),
    ("Dermatobia", 2, 0, 0, 1),
    ("29jaga", 2, 8, 0, 3),
    ("島鉄雄akira", 2, 1, 0, 3),
    ("DexterMorgan-67", 2, 2, 0, 3),
    ("千年战斗女仆天童爱丽丝", 2, 3, 0, 4),
    ("识小宝", 1, 6, 0, 3),
    ("Ranol", 1, 1, 4, 4),
    ("masuda#2", 2, 0, 0, 2),
    ("SergentCriss", 2, 3, 0, 4),
    ("Болотная блядота", 2, 1, 0, 4),
    ("DanilZombak2018", 2, 1, 0, 1),
    ("Goaskthetwins", 1, 3, 0, 3),
    ("ValeriaoDaGalera", 1, 0, 0, 2),
    ("Tree_D", 1, 3, 1, 4),
    ("MetalGearSteam", 1, 1, 0, 1),
    ("DR0SHU", 1, 5, 0, 1),
    ("ThicccMeatyShaft", 1, 2, 0, 1),
    ("_68342700", 2, 1, 0, 5),
    ("Samurontai", 1, 0, 0, 3),
    ("The_Interceptor_", 2, 3, 0, 2),
    ("2682823489", 1, 0, 0, 3),
    ("VanishingDr4gon2", 2, 1, 0, 3),
    ("RAIJUU", 1, 3, 0, 2),
    ("edgar_521", 2, 6, 0, 0),
]

PLAYERS: list[PlayerTruth] = ReplayBattleLogAssertions.build_players(
    _PLAYER_SCALARS,
    "Ranol",
    _REPLAY_TRUTH_DATA,
)


class TestMetadata(ReplayMetadataAssertions, ReplayBattleLogAssertions):
    SESSION_ID = SESSION_ID
    PLAYERS = PLAYERS
    BATTLE_LOG_PATH = BATTLE_LOG_PATH
    REPLAY_TRUTH_DATA = _REPLAY_TRUTH_DATA
    REQUIRE_MUNITION_LINES = True
    REQUIRE_CRASH_LINES = True


@pytest.mark.parametrize("truth", PLAYERS, ids=lambda truth: truth.username)
class TestAllPlayers(ReplayPlayerAssertions):
    pass
