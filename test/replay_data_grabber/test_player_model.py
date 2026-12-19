import json

import pytest

from src.replay_data_grabber.models import MovementSamples, Player


def test_optional_player_enums_round_trip_as_json_null() -> None:
    player = Player(platform_type=None, country=None)

    serialized = json.loads(player.model_dump_json())

    assert serialized["platform_type"] is None
    assert serialized["country"] is None
    assert serialized["movement"]["tracks"] == []
    assert Player.model_validate_json(json.dumps(serialized)) == player


def test_optional_player_enums_accept_legacy_none_strings() -> None:
    player = Player.model_validate(
        {
            "platform_type": "None",
            "country": "None",
        }
    )

    assert player.platform_type is None
    assert player.country is None


def test_movement_series_must_align_by_sample_index() -> None:
    with pytest.raises(ValueError, match="Movement position arrays must align"):
        MovementSamples(
            t_ms=[0, 100],
            position={"x_m": [1.0], "y_m": [2.0, 2.0], "z_m": [3.0, 3.0]},
        )

    with pytest.raises(ValueError, match="yaw_deg must align with t_ms"):
        MovementSamples(
            t_ms=[0, 100],
            position={"x_m": [1.0, 2.0], "y_m": [2.0, 2.0], "z_m": [3.0, 3.0]},
            orientation={"yaw_deg": [90.0]},
        )


def test_unavailable_movement_orientation_series_are_omitted_from_json() -> None:
    player = Player(
        movement={
            "tracks": [
                {
                    "entity_type": "ground_vehicle",
                    "entity_name": "test_tank",
                    "life_index": 1,
                    "samples": {
                        "t_ms": [0],
                        "position": {
                            "x_m": [1.0],
                            "y_m": [2.0],
                            "z_m": [3.0],
                        },
                        "orientation": {"yaw_deg": [90.0]},
                    },
                },
                {
                    "entity_type": "ground_vehicle",
                    "entity_name": "test_tank",
                    "life_index": 2,
                    "samples": {
                        "t_ms": [100],
                        "position": {
                            "x_m": [4.0],
                            "y_m": [5.0],
                            "z_m": [6.0],
                        },
                    },
                },
            ]
        }
    )

    serialized = json.loads(player.model_dump_json())
    first_samples = serialized["movement"]["tracks"][0]["samples"]
    second_samples = serialized["movement"]["tracks"][1]["samples"]
    assert first_samples["orientation"] == {"yaw_deg": [90.0]}
    assert "orientation" not in second_samples
    assert Player.model_validate_json(json.dumps(serialized)) == player
