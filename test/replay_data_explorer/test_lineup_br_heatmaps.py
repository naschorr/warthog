from importlib import import_module

import pandas as pd
import pytest

from src.replay_data_explorer.graphs import (
    create_all_player_heatmap_incomplete_loadout_rate_by_country_and_player_br,
    create_all_player_heatmap_mean_lineup_br_delta_by_country_and_player_br,
    create_all_player_heatmap_incomplete_lineup_rate_delta_by_country_and_player_br,
    create_all_player_heatmap_mean_lineup_br_delta_difference_by_country_and_player_br,
)

incomplete_lineup_delta_graph = import_module(
    "src.replay_data_explorer.graphs.all_player."
    "heatmap_incomplete_lineup_rate_delta_by_country_and_player_br"
)


def test_incomplete_loadout_heatmap_uses_player_br_and_valid_lineup_denominator():
    rows = []
    for index in range(10):
        lineup_size = 4 if index < 4 else (6 if index == 4 else 5)
        rows.append(
            {
                "battle_rating": 7.0,
                "player.battle_rating": 4.0,
                "player.country": "USA",
                "player.username": f"player-{index}",
                "player.lineup": [f"vehicle-{item}" for item in range(lineup_size)],
                "session_id": f"session-{index}",
            }
        )
    rows.extend(
        [
            {
                "battle_rating": 7.0,
                "player.battle_rating": 4.0,
                "player.country": "USA",
                "player.username": "empty-lineup",
                "player.lineup": [],
                "session_id": "empty-lineup",
            },
            {
                "battle_rating": 7.0,
                "player.battle_rating": 4.0,
                "player.country": "USA",
                "player.username": "missing-lineup",
                "player.lineup": None,
                "session_id": "missing-lineup",
            },
            {
                "battle_rating": 7.0,
                "player.battle_rating": 4.0,
                "player.country": "USA",
                "player.username": "malformed-lineup",
                "player.lineup": ["vehicle", None],
                "session_id": "malformed-lineup",
            },
            {
                "battle_rating": 3.0,
                "player.battle_rating": 4.0,
                "player.country": "USA",
                "player.username": "over-match-br",
                "player.lineup": ["vehicle"],
                "session_id": "over-match-br",
            },
        ]
    )

    figure = create_all_player_heatmap_incomplete_loadout_rate_by_country_and_player_br(
        pd.DataFrame(rows)
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == ["4.0"]
    assert list(heatmap.y) == ["USA"]
    assert heatmap.z[0][0] == pytest.approx(40.0)
    assert "Incomplete Lineup Rate: 40.0%" in heatmap.customdata[0][0]
    assert "Player Appearances: 10" in heatmap.customdata[0][0]
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Incomplete Lineup Rate by Country" in annotation.text
    )
    assert "Replays: 10" in title
    assert "Players: 10" in title
    assert "Max Lineup Size: 4 vehicles" in title
    assert "Player Appearances" not in title
    assert "Unique Players" not in title
    assert any(
        annotation.text == "40.0"
        for annotation in figure.layout.annotations
    )
    assert not any(
        "fewer than 5 vehicles" in annotation.text
        for annotation in figure.layout.annotations
    )


def test_incomplete_lineup_heatmap_can_measure_single_vehicle_lineups():
    rows = [
        {
            "battle_rating": 7.0,
            "player.battle_rating": br,
            "player.country": "USA",
            "player.username": f"player-{br}-{index}",
            "player.lineup": [
                f"vehicle-{item}"
                for item in range(1 if index < single_vehicle_count else 2)
            ],
            "session_id": f"session-{br}-{index}",
        }
        for br, single_vehicle_count in ((4.0, 2), (5.0, 7))
        for index in range(10)
    ]

    figure = create_all_player_heatmap_incomplete_loadout_rate_by_country_and_player_br(
        pd.DataFrame(rows),
        max_lineup_size=1,
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == ["4.0", "5.0"]
    assert list(heatmap.y) == ["USA"]
    assert heatmap.z[0][0] == pytest.approx(20.0)
    assert heatmap.z[0][1] == pytest.approx(70.0)
    assert heatmap.zmin == pytest.approx(20.0)
    assert heatmap.zmax == pytest.approx(70.0)
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Incomplete Lineup Rate by Country" in annotation.text
    )
    assert "Max Lineup Size: 1 vehicle" in title


def test_incomplete_lineup_team_delta_is_allies_minus_enemies(monkeypatch):
    monkeypatch.setattr(
        incomplete_lineup_delta_graph, "_MINIMUM_REPLAYS_PER_SIDE", 1
    )
    rows = [
        {
            "session_id": "match-1",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Ranol",
            "player.team": 1,
            "player.country": "USA",
            "player.lineup": [f"author-{index}" for index in range(5)],
        },
        {
            "session_id": "match-1",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Ally incomplete",
            "player.team": 1,
            "player.country": "Germany",
            "player.lineup": [f"ally-short-{index}" for index in range(4)],
        },
        {
            "session_id": "match-1",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Ally complete",
            "player.team": 1,
            "player.country": "Germany",
            "player.lineup": [f"ally-full-{index}" for index in range(5)],
        },
        {
            "session_id": "match-1",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Enemy one",
            "player.team": 2,
            "player.country": "Germany",
            "player.lineup": [f"enemy-one-{index}" for index in range(5)],
        },
        {
            "session_id": "match-1",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Enemy two",
            "player.team": 2,
            "player.country": "Germany",
            "player.lineup": [f"enemy-two-{index}" for index in range(5)],
        },
        {
            "session_id": "unrelated-match",
            "battle_rating": 7.0,
            "player.battle_rating": 4.0,
            "player.username": "Other player",
            "player.team": 1,
            "player.country": "Germany",
            "player.lineup": ["unrelated-short"],
        },
    ]

    figure = create_all_player_heatmap_incomplete_lineup_rate_delta_by_country_and_player_br(
        pd.DataFrame(rows),
        player_name="Ranol",
        max_lineup_size=4,
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == ["4.0"]
    assert list(heatmap.y) == ["Germany"]
    assert heatmap.z[0][0] == pytest.approx(50.0)
    assert "Allied Incomplete Lineup Rate: 50.0%" in heatmap.customdata[0][0]
    assert "Enemy Incomplete Lineup Rate: 0.0%" in heatmap.customdata[0][0]
    assert "50.0 percentage points" in heatmap.customdata[0][0]
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Incomplete Lineup Difference: Author's Team vs Enemies"
        in annotation.text
    )
    assert "Player: Ranol" in title
    assert "Replays: 1" in title
    assert "Players: 5" in title
    assert "Max Lineup Size: 4 vehicles" in title


def test_mean_lineup_br_delta_heatmap_uses_lineup_mean_not_player_br_delta():
    rows = [
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 4.25,
            "player.battle_rating_delta": -2.0,
            "player.country": "Germany",
            "player.username": f"player-{index}",
            "session_id": f"session-{index}",
        }
        for index in range(10)
    ]

    figure = create_all_player_heatmap_mean_lineup_br_delta_by_country_and_player_br(
        pd.DataFrame(rows)
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == ["4.0"]
    assert list(heatmap.y) == ["Germany"]
    assert heatmap.z[0][0] == pytest.approx(-1.75)
    assert "Mean Lineup BR: 4.25" in heatmap.customdata[0][0]
    assert "Mean Match BR: 6.00" in heatmap.customdata[0][0]
    assert "Mean Lineup BR Delta (Lineup - Match): -1.75" in heatmap.customdata[0][0]
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Mean Lineup BR Delta" in annotation.text
    )
    assert "Replays: 10" in title
    assert "Players: 10" in title
    assert "Player Appearances" not in title
    assert "Unique Players" not in title


def test_mean_lineup_br_delta_color_scale_spans_visible_cell_min_and_max():
    rows = [
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 4.5,
            "player.country": "USA",
            "player.username": f"low-{index}",
            "session_id": f"low-{index}",
        }
        for index in range(10)
    ]
    rows.extend(
        {
            "battle_rating": 6.0,
            "player.battle_rating": 5.0,
            "player.mean_battle_rating": 5.8,
            "player.country": "Germany",
            "player.username": f"high-{index}",
            "session_id": f"high-{index}",
        }
        for index in range(10)
    )
    rows.extend(
        {
            "battle_rating": 6.0,
            "player.battle_rating": 6.0,
            "player.mean_battle_rating": 1.0,
            "player.country": "France",
            "player.username": f"hidden-{index}",
            "session_id": f"hidden-{index}",
        }
        for index in range(9)
    )

    figure = create_all_player_heatmap_mean_lineup_br_delta_by_country_and_player_br(
        pd.DataFrame(rows)
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert heatmap.zmin == pytest.approx(-1.5)
    assert heatmap.zmax == pytest.approx(-0.2)
    assert heatmap.zmid is None


def test_mean_lineup_br_delta_heatmap_ignores_missing_or_invalid_lineup_ratings():
    rows = [
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 4.0,
            "player.country": "USA",
            "player.username": f"valid-{index}",
            "session_id": f"valid-{index}",
        }
        for index in range(10)
    ]
    rows.extend(
        [
            {
                "battle_rating": 6.0,
                "player.battle_rating": 4.0,
                "player.mean_battle_rating": 0.0,
                "player.country": "USA",
                "player.username": "zero-rating",
                "session_id": "zero-rating",
            },
            {
                "battle_rating": 6.0,
                "player.battle_rating": 4.0,
                "player.mean_battle_rating": None,
                "player.country": "USA",
                "player.username": "missing-rating",
                "session_id": "missing-rating",
            },
        ]
    )

    figure = create_all_player_heatmap_mean_lineup_br_delta_by_country_and_player_br(
        pd.DataFrame(rows)
    )

    assert figure is not None
    assert figure.data[0].z[0][0] == pytest.approx(-2.0)
    assert "Player Appearances: 10" in figure.data[0].customdata[0][0]


def test_mean_lineup_br_delta_team_difference_is_authors_team_minus_enemies(
    monkeypatch,
):
    graph_module = import_module(
        "src.replay_data_explorer.graphs.all_player."
        "heatmap_mean_lineup_br_delta_difference_by_country_and_player_br"
    )
    monkeypatch.setattr(graph_module, "_MINIMUM_REPLAYS_PER_SIDE", 1)
    rows = [
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 5.0,
            "player.country": "USA",
            "player.username": "Ranol",
            "player.team": 1,
            "session_id": "match-1",
        },
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 4.5,
            "player.country": "USA",
            "player.username": "Ally",
            "player.team": 1,
            "session_id": "match-1",
        },
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 5.5,
            "player.country": "USA",
            "player.username": "Enemy",
            "player.team": 2,
            "session_id": "match-1",
        },
        {
            "battle_rating": 6.0,
            "player.battle_rating": 4.0,
            "player.mean_battle_rating": 6.0,
            "player.country": "USA",
            "player.username": "Unrelated",
            "player.team": 2,
            "session_id": "unrelated-match",
        },
    ]

    figure = create_all_player_heatmap_mean_lineup_br_delta_difference_by_country_and_player_br(
        pd.DataFrame(rows),
        player_name="Ranol",
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == ["4.0"]
    assert list(heatmap.y) == ["USA"]
    assert heatmap.z[0][0] == pytest.approx(-0.75)
    assert "Mean Lineup BR Delta Difference" in heatmap.customdata[0][0]
    assert "Author's Team Mean Lineup BR Delta: -1.25" in heatmap.customdata[0][0]
    assert "Enemies' Mean Lineup BR Delta: -0.50" in heatmap.customdata[0][0]
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Mean Lineup BR Delta Difference: Author's Team vs Enemies"
        in annotation.text
    )
    assert "Player: Ranol" in title
    assert "Replays: 1" in title
    assert "Players: 3" in title
