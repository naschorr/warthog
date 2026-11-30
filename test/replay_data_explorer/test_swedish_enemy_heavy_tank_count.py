from datetime import datetime

import pandas as pd

from src.replay_data_explorer.graphs.player.swedish_enemy_heavy_tank_count import (
    create_swedish_enemy_heavy_tank_count_figure,
)


def test_swedish_enemy_heavy_tank_graph_uses_standard_title_and_subtitle() -> None:
    player_performance_df = pd.DataFrame(
        [
            {
                "session_id": "match-1",
                "start_time": datetime(2026, 1, 1),
                "level": "test-map",
                "battle_rating": 4.0,
                "player.country": "Sweden",
                "player.battle_rating": 4.0,
                "player.team": 1,
            },
            {
                "session_id": "match-2",
                "start_time": datetime(2026, 1, 2),
                "level": "test-map",
                "battle_rating": 4.3,
                "player.country": "Sweden",
                "player.battle_rating": 4.3,
                "player.team": 1,
            },
            {
                "session_id": "invalid-br-match",
                "start_time": datetime(2026, 1, 3),
                "level": "test-map",
                "battle_rating": 4.0,
                "player.country": "Sweden",
                "player.battle_rating": 4.3,
                "player.team": 1,
            },
        ]
    )
    global_performance_df = pd.DataFrame(
        [
            {
                "session_id": "match-1",
                "player.team": 2,
                "player.lineup": [],
            },
            {
                "session_id": "match-2",
                "player.team": 2,
                "player.lineup": [],
            },
            {
                "session_id": "invalid-br-match",
                "player.team": 2,
                "player.lineup": [],
            },
        ]
    )

    figure = create_swedish_enemy_heavy_tank_count_figure(
        player_performance_df,
        global_performance_df,
    )

    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if annotation.xref == "paper"
        and annotation.yref == "paper"
        and annotation.y > 1
    )
    assert title.startswith("Enemy Heavy Tank Percentage")
    assert "Player:" not in title
    assert "Battles: 2" in title
    assert "Country: Sweden" in title
    assert "Player Battle Ratings" not in title

    traces = {trace.name: trace for trace in figure.data}
    br_40_color = "#0000ff"
    br_43_color = "#FF5A00"
    assert traces["BR 4.0"].marker.color == br_40_color
    assert traces["BR 4.3"].marker.color == br_43_color
    assert traces["No enemy heavy tanks (BR 4.0)"].marker.color == br_40_color
    assert traces["No enemy heavy tanks (BR 4.3)"].marker.color == br_43_color
    assert traces["No enemy heavy tanks (BR 4.0)"].marker.symbol == "circle-open"
    assert traces["No enemy heavy tanks (BR 4.3)"].marker.symbol == "diamond-open"
