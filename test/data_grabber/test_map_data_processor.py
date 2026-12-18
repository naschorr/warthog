import json
from pathlib import Path

import pytest

import src.common
from src.data_grabber.configuration import MapDataProcessorConfig
from src.data_grabber.services.map_data_processor import MapDataProcessor


def test_map_processor_writes_versioned_map_and_mission_metadata(tmp_path: Path):
    repository_path = tmp_path / "repository"
    map_path = repository_path / "aces.vromfs.bin_u" / "levels" / "avg_soviet_range.blkx"
    mission_path = (
        repository_path
        / "mis.vromfs.bin_u"
        / "gamedata"
        / "missions"
        / "cta"
        / "tanks"
        / "soviet_range"
        / "soviet_range_dom.blkx"
    )
    map_path.parent.mkdir(parents=True)
    mission_path.parent.mkdir(parents=True)
    map_path.write_text(
        json.dumps(
            {
                "tankMapCoord0": [0.0, 0.0],
                "tankMapCoord1": [4096.0, 4096.0],
            }
        ),
        encoding="utf-8",
    )
    mission_path.write_text(
        json.dumps(
            {
                "mission_settings": {
                    "mission": {"level": "levels/avg_soviet_range.bin"},
                    "briefing": {
                        "part": [
                            {
                                "slide": {
                                    "icon": [
                                        {
                                            "icontype": "basezone_A",
                                            "side": "neutral",
                                            "target": "dom_capture_area_01_arcade",
                                        },
                                        {
                                            "icontype": "basezone_B",
                                            "side": "neutral",
                                            "target": "briefing_captureZone02",
                                        },
                                    ],
                                    "battleArea": {
                                        "target": "dom_battle_area_arcade"
                                    }
                                }
                            }
                        ]
                    }
                },
                "areas": {
                    "dom_battle_area_arcade": {
                        "type": "Box",
                        "tm": [
                            [-0.00011019, 0.0, 1700.0],
                            [0.0, 400.0, 0.0],
                            [-1700.0, 0.0, -0.000110188],
                            [2003.59, -19.5642, 2023.27],
                        ],
                    },
                    "dom_capture_area_01_arcade": {
                        "type": "Cylinder",
                        "tm": [
                            [45.0, 0.0, 0.0],
                            [0.0, 46.95, 0.0],
                            [0.0, 0.0, 45.0],
                            [100.0, 342.0, 200.0],
                        ],
                    },
                    "briefing_captureZone02": {
                        "type": "Point",
                        "tm": [
                            [1.0, 0.0, 0.0],
                            [0.0, 1.0, 0.0],
                            [0.0, 0.0, 1.0],
                            [300.0, 25.0, 400.0],
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    spawn_template_path = (
        mission_path.parent / "mainareas" / "soviet_range_spawn_template.blkx"
    )
    spawn_template_path.parent.mkdir(parents=True)
    spawn_template_path.write_text(
        json.dumps(
            {
                "areas": {
                    "t2_tankSpawn01_zone02": {
                        "type": "Sphere",
                        "tm": [
                            [0.0, 0.0, 6.0],
                            [0.0, 6.0, 0.0],
                            [-6.0, 0.0, 0.0],
                            [20.0, 1.0, 30.0],
                        ],
                    },
                    "t2_tankSpawn01_zone01": {
                        "type": "Sphere",
                        "tm": [
                            [0.0, 0.0, 4.0],
                            [0.0, 4.0, 0.0],
                            [-4.0, 0.0, 0.0],
                            [10.0, 1.0, 15.0],
                        ],
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    output_directory = tmp_path / "map_data"
    processor = MapDataProcessor(
        MapDataProcessorConfig(processed_data_directory_path=output_directory)
    )

    processor.process_data(
        repository_version="2.0",
        repository_path=repository_path,
    )

    output_path = output_directory / "processed_map_data.2.0.json"
    processed_data = json.loads(output_path.read_text(encoding="utf-8"))
    assert processed_data["maps"]["avg_soviet_range"]["map_bounds"] == [
        0.0,
        4096.0,
        0.0,
        4096.0,
    ]
    assert processed_data["maps"]["avg_soviet_range"]["spawn_zones"] == {
        "2": {"1": [[10.0, 15.0, 4.0], [20.0, 30.0, 6.0]]}
    }
    assert processed_data["missions"][
        "gamedata/missions/cta/tanks/soviet_range/soviet_range_dom.blk"
    ]["mission_battle_areas"][0] == pytest.approx(
        [303.58988981, 3703.59011019, 323.269889812, 3723.270110188]
    )
    assert processed_data["missions"][
        "gamedata/missions/cta/tanks/soviet_range/soviet_range_dom.blk"
    ]["mission_objectives"] == [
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
        },
        {
            "label": "B",
            "target": "briefing_captureZone02",
            "side": "neutral",
            "shape": "Point",
            "transform": [
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
                [300.0, 25.0, 400.0],
            ],
        },
    ]
    assert processor.is_version_processed("2.0")
