from pathlib import Path

from src.replay_data_grabber.models import Player, Replay
from src.replay_data_grabber.services import replay_movement_service


def _sample(
    time_ms: int,
    x: float,
    *,
    yaw: float | None = None,
    confidence: str = "inferred",
) -> dict:
    return {
        "time_ms": time_ms,
        "position": {"x": x, "height": 2.0, "z": x + 1.0},
        "hull_heading_degrees": yaw,
        "identity": {
            "player_slot": 4,
            "entity_id": 2052,
            "vehicle": "test_tank",
            "mapping_confidence": confidence,
        },
    }


def _window(
    start_ms: int,
    end_ms: int,
    *,
    life_start_offset: int,
    spawn_time_ms: int | None = None,
) -> dict:
    return {
        "player_slot": 4,
        "entity_id": 2052,
        "vehicle": "test_tank",
        "start_ms": start_ms,
        "end_ms": end_ms,
        "life_start_offset": life_start_offset,
        "spawn_time_ms": spawn_time_ms,
    }


def test_populate_player_movement_compacts_attributed_samples(monkeypatch) -> None:
    replay = Replay(players=[Player(slot=4, username="Ranol")])
    extracted = {
        "ground_sync": {
            "tracks": {
                7: [
                    _sample(100, 1.0, yaw=90.0),
                    _sample(200, 2.0, yaw=91.0),
                ],
                8: [
                    _sample(200, 2.0, yaw=92.0, confidence="corroborated"),
                    _sample(300, 3.0),
                ],
            },
            "identity_windows": {
                "7": [_window(100, 200, life_start_offset=10, spawn_time_ms=95)],
                "8": [_window(200, 300, life_start_offset=10, spawn_time_ms=95)],
            },
        }
    }
    monkeypatch.setattr(
        replay_movement_service,
        "extract_movement_data",
        lambda replay_path, **kwargs: extracted,
    )

    replay_movement_service.populate_player_movement(Path("match.wrpl"), replay)

    tracks = replay.players[0].movement.tracks
    assert len(tracks) == 1
    track = tracks[0]
    assert track.entity_type == "ground_vehicle"
    assert track.entity_name == "test_tank"
    assert track.life_index == 1
    assert track.spawn_time_ms == 95
    assert track.samples.t_ms == [100, 200, 300]
    assert track.samples.position.x_m == [1.0, 2.0, 3.0]
    assert track.samples.position.y_m == [2.0, 2.0, 2.0]
    assert track.samples.position.z_m == [2.0, 3.0, 4.0]
    assert track.samples.orientation is not None
    assert track.samples.orientation.yaw_deg == [90.0, 92.0, None]


def test_populate_player_movement_keeps_vehicle_lives_separate(monkeypatch) -> None:
    replay = Replay(players=[Player(slot=4, username="Ranol")])
    extracted = {
        "ground_sync": {
            "tracks": {
                7: [_sample(100, 1.0, yaw=90.0)],
                8: [_sample(500, 5.0, yaw=180.0)],
            },
            "identity_windows": {
                "7": [_window(100, 100, life_start_offset=10, spawn_time_ms=95)],
                "8": [_window(500, 500, life_start_offset=400, spawn_time_ms=450)],
            },
        }
    }
    monkeypatch.setattr(
        replay_movement_service,
        "extract_movement_data",
        lambda replay_path, **kwargs: extracted,
    )

    replay_movement_service.populate_player_movement(Path("match.wrpl"), replay)

    tracks = replay.players[0].movement.tracks
    assert [(track.life_index, track.spawn_time_ms) for track in tracks] == [
        (1, 95),
        (2, 450),
    ]
