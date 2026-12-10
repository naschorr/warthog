import importlib
from types import SimpleNamespace

import pandas as pd

from src.common.enums import VehicleType

graph = importlib.import_module(
    "src.replay_data_explorer.graphs.all_player."
    "heatmap_lineup_ground_vehicle_type_frequency_by_country_and_player_br"
)


def test_appearance_highlights_are_bounded_without_filtering_pie_groups(monkeypatch):
    vehicles = {
        "light_tank_2_7": SimpleNamespace(
            vehicle_type=VehicleType.LIGHT_TANK,
            country=SimpleNamespace(value="USA"),
        ),
        "light_tank_3_0": SimpleNamespace(
            vehicle_type=VehicleType.LIGHT_TANK,
            country=SimpleNamespace(value="USA"),
        ),
        "medium_tank_9_3": SimpleNamespace(
            vehicle_type=VehicleType.MEDIUM_TANK,
            country=SimpleNamespace(value="USA"),
        ),
        "heavy_tank_10_3": SimpleNamespace(
            vehicle_type=VehicleType.HEAVY_TANK,
            country=SimpleNamespace(value="USA"),
        ),
    }
    looked_up = []

    def get_vehicle(internal_name):
        looked_up.append(internal_name)
        return vehicles.get(internal_name)

    monkeypatch.setattr(graph.vehicle_service, "get_vehicles_by_internal_name", get_vehicle)

    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 10.3,
                "author": {"battle_rating": 9.3},
                "player.battle_rating": 2.7,
                "player.country": "USA",
                "player.lineup": ["light_tank_2_7"],
                "session_id": "below-lower-bound",
                "status": "success",
            },
            {
                "battle_rating": 10.3,
                "author": {"battle_rating": 9.3},
                "player.battle_rating": 3.0,
                "player.country": "USA",
                "player.lineup": ["light_tank_3_0"],
                "session_id": "lower-bar-bound",
                "status": "success",
            },
            {
                "battle_rating": 10.3,
                "author": {"battle_rating": 9.3},
                "player.battle_rating": 9.3,
                "player.country": "USA",
                "player.lineup": ["medium_tank_9_3"],
                "session_id": "up-tiered-match",
                "status": "success",
            },
            {
                "battle_rating": 10.3,
                "author": {"battle_rating": 9.3},
                "player.battle_rating": 10.3,
                "player.country": "USA",
                "player.lineup": ["heavy_tank_10_3"],
                "session_id": "over-author-cap",
                "status": "success",
            },
        ]
    )

    figure = graph.create_heatmap_lineup_ground_vehicle_type_frequency_by_country_and_player_br(
        performance_df,
        min_appearances=1,
    )

    assert figure is not None
    pies = [trace for trace in figure.data if trace.type == "pie"]
    assert len(pies) == 4
    for br, vehicle_type in (
        (2.7, "Light Tank"),
        (3.0, "Light Tank"),
        (9.3, "Medium Tank"),
        (10.3, "Heavy Tank"),
    ):
        pie = next(
            pie for pie in pies if f"Player BR: {br:.1f}" in pie.hovertext[0]
        )
        assert pie.labels == (vehicle_type,)
        assert pie.values == (1,)

    highlight_shapes = list(figure.layout.shapes)
    assert highlight_shapes
    assert all(shape.y0 == 0.0 and shape.y1 == 1.0 for shape in highlight_shapes)
    assert all(shape.x0 >= 0.25 and shape.x1 <= 0.75 for shape in highlight_shapes)
    assert any(annotation.text == "2.7" for annotation in figure.layout.annotations)
    assert any(annotation.text == "10.3" for annotation in figure.layout.annotations)
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Appearance Bar BRs" in annotation.text
    )
    assert "Appearance Bar BRs: 3.0-9.3" in title
    assert "Total Replays: 4" in title
    assert looked_up == [
        "light_tank_2_7",
        "light_tank_3_0",
        "medium_tank_9_3",
        "heavy_tank_10_3",
    ]
