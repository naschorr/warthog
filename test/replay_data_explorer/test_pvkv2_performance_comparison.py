from datetime import datetime

import pandas as pd

from src.replay_data_explorer.graphs.player.line_pvkv2_performance_comparison import (
    create_line_pvkv2_performance_comparison,
)


def test_pvkv2_comparison_uses_vehicle_specific_event_details_for_kd() -> None:
    player_performance_df = pd.DataFrame(
        [
            {
                "session_id": "match-1",
                "status": "success",
                "start_time": datetime(2026, 1, 1),
                "battle_rating": 4.0,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": 0.0,
                "player.lineup": ["sw_pvkv_II"],
                "player.team": 1,
                "player.username": "Ranol",
                "player.score": 400,
                "player.kills": {
                    "air": 10,
                    "vehicles": [
                        {"killer_vehicle": "sw_pvkv_II"},
                        {"killer_vehicle": "sw_pvkv_II"},
                        {"killer_vehicle": "other_tank"},
                    ],
                },
                "player.deaths": {
                    "total": 3,
                    "vehicles": [
                        {"victim_vehicle": "sw_pvkv_II"},
                        {"victim_vehicle": "other_tank"},
                    ],
                },
            },
            {
                "session_id": "match-2",
                "status": "fail",
                "start_time": datetime(2026, 1, 2),
                "battle_rating": 4.0,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": 0.0,
                "player.lineup": ["sw_pvkv_II"],
                "player.team": 1,
                "player.username": "Ranol",
                "player.score": 200,
                "player.kills": {
                    "air": 2,
                    "vehicles": [{"killer_vehicle": "sw_pvkv_II"}],
                },
                "player.deaths": {"total": 0, "vehicles": []},
            },
        ]
    )
    global_performance_df = pd.DataFrame(
        [
            {"session_id": "match-1", "player.team": 1, "player.username": "Teammate", "player.score": 300},
            {"session_id": "match-2", "player.team": 1, "player.username": "Teammate", "player.score": 250},
        ]
    )

    figure = create_line_pvkv2_performance_comparison(
        player_performance_df,
        global_performance_df,
        player_name="Ranol",
    )

    kd_trace = next(trace for trace in figure.data if trace.name == "Pvkv II K/D")
    assert list(kd_trace.y) == [2.0, 1.0]
    assert [row[2] for row in kd_trace.customdata] == [2, 1]
    assert [row[3] for row in kd_trace.customdata] == [1, 0]
    assert kd_trace.yaxis == "y5"
    assert any("Pvkv II K/D Ratio per Match" in annotation.text for annotation in figure.layout.annotations)
