from datetime import datetime, timedelta, timezone

import src.common.configuration as common_configuration
from src.replay_data_explorer.configuration.configuration_models import (
    BoosterActivation,
    WarthogReplayDataExplorerConfig,
)
from src.replay_data_explorer.services import BoosterService


def _booster(
    activation_timestamp: datetime,
    amount_percent: int = 100,
    *,
    booster_type: str = "research",
    audience: str = "self",
    duration_matches: int = 5,
    duration_hours: int = 24,
) -> BoosterActivation:
    return BoosterActivation(
        activation_timestamp=activation_timestamp,
        type=booster_type,
        amount_percent=amount_percent,
        duration_matches=duration_matches,
        duration_hours=duration_hours,
        audience=audience,
    )


def test_active_boosters_expire_by_match_count_and_elapsed_time():
    activated_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    booster = _booster(activated_at, duration_matches=2, duration_hours=6)
    service = BoosterService([booster])
    match_starts = [
        activated_at,
        activated_at + timedelta(hours=1),
        activated_at + timedelta(hours=2),
    ]

    active_before_match_limit = service.get_active_boosters(
        match_starts[1],
        match_starts[1],
        match_start_times=match_starts,
    )
    expired_by_matches = service.get_active_boosters(
        match_starts[2] + timedelta(minutes=1),
        match_starts[2] + timedelta(minutes=1),
        match_start_times=match_starts,
    )
    hour_limited_service = BoosterService(
        [_booster(activated_at, duration_matches=10, duration_hours=6)]
    )
    expired_by_time = hour_limited_service.get_active_boosters(
        activated_at + timedelta(hours=6),
        activated_at + timedelta(hours=6),
        match_start_times=match_starts,
    )

    assert active_before_match_limit == [booster]
    assert expired_by_matches == []
    assert expired_by_time == []


def test_first_activation_timestamp_is_earliest_activation_in_utc():
    first_activation = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    service = BoosterService(
        [
            _booster(first_activation + timedelta(days=2)),
            _booster(first_activation),
        ]
    )

    assert service.first_activation_timestamp == first_activation
    assert BoosterService([]).first_activation_timestamp is None


def test_identical_match_timestamps_still_consume_separate_match_durations():
    activated_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    booster = _booster(activated_at, duration_matches=3)
    service = BoosterService([booster])
    repeated_match_starts = [
        activated_at,
        activated_at + timedelta(hours=1),
        activated_at + timedelta(hours=1),
    ]

    active_boosters = service.get_active_boosters(
        activated_at + timedelta(hours=2),
        activated_at + timedelta(hours=2),
        match_start_times=repeated_match_starts,
    )

    assert active_boosters == []


def test_stacking_penalty_uses_increasing_bonus_order_per_booster_group():
    activated_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    boosters = [
        _booster(activated_at, 10),
        _booster(activated_at + timedelta(minutes=1), 15),
        _booster(activated_at + timedelta(minutes=2), 20),
        _booster(activated_at, 50, audience="public"),
        _booster(activated_at, 30, booster_type="silver_lions"),
    ]

    effective = BoosterService.calculate_effective_boosters(boosters)
    by_amount = {
        booster.activation.amount_percent: booster.multiplier
        for booster in effective
        if booster.activation.audience.value == "self"
        and booster.activation.type.value == "research"
    }

    assert by_amount == {10: 0.4, 15: 0.6, 20: 1.0}
    assert len(effective) == 5


def test_booster_state_label_includes_effective_percentage():
    activated_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    boosters = [
        _booster(activated_at, 10),
        _booster(activated_at + timedelta(minutes=1), 15),
    ]

    label = BoosterService.get_booster_state_label(boosters)

    assert label == "Research (self): 15%, 10% -> 6%"


def test_replay_explorer_config_loads_booster_activations():
    activated_at = datetime(2026, 1, 1, 10, tzinfo=timezone.utc)

    config = WarthogReplayDataExplorerConfig.model_validate(
        {
            "boosters": [
                {
                    "activation_timestamp": activated_at.isoformat(),
                    "type": "silver_lions",
                    "amount": 100,
                    "duration_matches": 10,
                },
                {
                    "activation_timestamp": activated_at.isoformat(),
                    "type": "research",
                    "amount_percent": 250,
                    "duration_matches": 10,
                },
            ]
        }
    )

    assert len(config.boosters) == 2
    activation = config.boosters[0]
    assert activation.type.value == "silver_lions"
    assert activation.audience.value == "self"
    assert activation.duration_hours == 24
    assert "replay_data_explorer_config" in common_configuration.WarthogConfig.model_fields
