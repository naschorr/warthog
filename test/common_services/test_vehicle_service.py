import json
from datetime import datetime

import pytest

import src.common
from src.common.configuration import VehicleServiceConfig
from src.common.configuration import MapServiceConfig
import src.common.services.map_service as map_service
from src.common.services.vehicle_service import VehicleService


def test_vehicle_buckets_are_loaded_on_demand_and_cached(tmp_path):
    vehicle_data_directory = tmp_path / "vehicle_data"
    vehicle_data_directory.mkdir()
    older_path = vehicle_data_directory / "processed_vehicle_data.1.0.json"
    newer_path = vehicle_data_directory / "processed_vehicle_data.2.0.json"
    older_path.write_text("{}", encoding="utf-8")
    newer_path.write_text("{}", encoding="utf-8")

    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text(
        json.dumps(
            {
                "1.0": "2025-01-01 00:00:00",
                "2.0": "2025-02-01 00:00:00",
            }
        ),
        encoding="utf-8",
    )
    service = VehicleService(
        VehicleServiceConfig(
            processed_vehicle_data_directory_path=vehicle_data_directory,
            game_version_to_release_datetime_file_path=release_datetimes_path,
        )
    )
    loaded_paths = []
    service._load_vehicle_data_bucket = lambda path: loaded_paths.append(path) or {}

    assert loaded_paths == []
    service.get_all_vehicles(search_datetime=datetime(2025, 3, 1))
    service.get_all_vehicles(search_datetime=datetime(2025, 3, 1))
    assert loaded_paths == [newer_path]

    service.get_all_vehicles(search_datetime=datetime(2025, 1, 15))
    assert loaded_paths == [newer_path, older_path]


def test_map_service_reads_versioned_map_and_mission_bounds(tmp_path):
    map_data_directory = tmp_path / "processed_map_data"
    map_data_directory.mkdir()
    processed_data_path = map_data_directory / "processed_map_data.2.0.json"
    processed_data_path.write_text(
        json.dumps(
            {
                "maps": {
                    "avg_soviet_range": {
                        "map_bounds": [0.0, 4096.0, 0.0, 4096.0],
                        "spawn_zones": {
                            "2": {"1": [[10.0, 15.0, 4.0], [20.0, 30.0, 6.0]]}
                        },
                    }
                },
                "missions": {
                    "gamedata/missions/cta/tanks/soviet_range/soviet_range_dom.blk": {
                        "mission_battle_areas": [
                            [303.59, 3703.59, 323.27, 3723.27]
                        ],
                        "mission_objectives": [
                            {
                                "label": "A",
                                "target": "dom_capture_area_01_arcade",
                                "side": "neutral",
                                "shape": "Cylinder",
                                "transform": [
                                    [45.0, 0.0, 0.0],
                                    [0.0, 46.95, 0.0],
                                    [0.0, 0.0, 45.0],
                                    [100.0, 342.0, 200.0],
                                ],
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text(
        json.dumps({"2.0": "2025-02-01 00:00:00"}),
        encoding="utf-8",
    )
    service = map_service.MapService(
        MapServiceConfig(
            processed_map_data_directory_path=map_data_directory,
            game_version_to_release_datetime_file_path=release_datetimes_path,
        )
    )

    metadata = service.get_map_metadata(
        "avg_soviet_range",
        "gamedata/missions/cta/tanks/soviet_range/soviet_range_dom.blk",
        search_datetime=datetime(2025, 2, 2),
    )

    assert metadata.map_bounds == (0.0, 4096.0, 0.0, 4096.0)
    assert metadata.spawn_zones == {
        2: {1: ((10.0, 15.0, 4.0), (20.0, 30.0, 6.0))}
    }
    assert metadata.mission_battle_areas[0] == pytest.approx(
        (303.59, 3703.59, 323.27, 3723.27)
    )
    assert metadata.mission_objectives[0].label == "A"
    assert metadata.mission_objectives[0].target == "dom_capture_area_01_arcade"
    assert metadata.mission_objectives[0].side == "neutral"
    assert metadata.mission_objectives[0].shape == "Cylinder"
    assert metadata.mission_objectives[0].transform == (
        (45.0, 0.0, 0.0),
        (0.0, 46.95, 0.0),
        (0.0, 0.0, 45.0),
        (100.0, 342.0, 200.0),
    )
    assert service.get_map_metadata(
        "avg_soviet_range",
        search_datetime=datetime(2025, 2, 2),
    ).map_bounds == (0.0, 4096.0, 0.0, 4096.0)


def test_map_service_rejects_mission_paths_outside_datamine_tree():
    service = map_service.MapService()

    with pytest.raises(ValueError, match="Invalid datamine mission settings path"):
        service.get_map_metadata(
            "avg_soviet_range",
            "gamedata/../../secrets.blk",
        )


def test_map_service_uses_replay_version_bucket(tmp_path):
    map_data_directory = tmp_path / "processed_map_data"
    map_data_directory.mkdir()
    (map_data_directory / "processed_map_data.1.0.json").write_text(
        json.dumps(
            {
                "maps": {
                    "avg_soviet_range": {
                        "map_bounds": [0, 100, 0, 100],
                        "spawn_zones": {"1": {"1": [[10, 15, 5]]}},
                    }
                },
                "missions": {},
            }
        ),
        encoding="utf-8",
    )
    (map_data_directory / "processed_map_data.2.0.json").write_text(
        json.dumps(
            {
                "maps": {
                    "avg_soviet_range": {
                        "map_bounds": [0, 200, 0, 200],
                        "spawn_zones": {"2": {"1": [[20, 25, 6]]}},
                    }
                },
                "missions": {},
            }
        ),
        encoding="utf-8",
    )
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text(
        json.dumps(
            {
                "1.0": "2025-01-01 00:00:00",
                "2.0": "2025-02-01 00:00:00",
            }
        ),
        encoding="utf-8",
    )
    service = map_service.MapService(
        MapServiceConfig(
            processed_map_data_directory_path=map_data_directory,
            game_version_to_release_datetime_file_path=release_datetimes_path,
        )
    )

    assert service.get_map_metadata(
        "avg_soviet_range",
        search_datetime=datetime(2025, 1, 15),
    ).spawn_zones == {1: {1: ((10.0, 15.0, 5.0),)}}
    assert service.get_map_metadata(
        "avg_soviet_range",
        search_datetime=datetime(2025, 2, 2),
    ).spawn_zones == {2: {1: ((20.0, 25.0, 6.0),)}}
