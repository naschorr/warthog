from importlib import import_module

import numpy as np
import pandas as pd
import pytest

from src.replay_data_explorer.graphs.player.heatmap_country_team_score_delta import (
    create_heatmap_country_team_score_delta,
)
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_COLOR_SCALE,
)

country_team_score_graph = import_module(
    "src.replay_data_explorer.graphs.player.heatmap_country_team_score_delta"
)


@pytest.fixture
def allow_small_replay_counts(monkeypatch):
    monkeypatch.setattr(country_team_score_graph, "_MINIMUM_REPLAYS_PER_SIDE", 1)


def _player_row(
    session_id: str,
    username: str,
    team: int,
    country: str,
    score: int,
    *,
    battle_rating: float = 4.0,
    replay_battle_rating: float = 4.0,
) -> dict[str, object]:
    return {
        "session_id": session_id,
        "battle_rating": replay_battle_rating,
        "player.username": username,
        "player.team": team,
        "player.country": country,
        "player.score": score,
        "player.battle_rating": battle_rating,
    }


def _country_row_index(figure, country: str) -> int:
    return list(figure.data[0].y).index(country)


def test_country_team_heatmap_compares_country_by_team_and_author_nation(
    allow_small_replay_counts,
):
    performance_df = pd.DataFrame(
        [
            _player_row("usa-ally", "Ranol", 1, "USA", 100),
            _player_row("usa-ally", "Ally", 1, "Germany", 1000),
            _player_row("usa-ally", "Italy ally", 1, "Italy", 500),
            _player_row("usa-ally", "Enemy", 2, "Russia", 700),
            _player_row("usa-enemy", "Ranol", 1, "USA", 100),
            _player_row("usa-enemy", "Enemy", 2, "Germany", 600),
            _player_row("usa-enemy", "Ally", 1, "Russia", 900),
            _player_row("russia-ally", "Ranol", 1, "Russia", 100),
            _player_row("russia-ally", "Ally", 1, "Germany", 800),
            _player_row("russia-ally", "Enemy", 2, "USA", 900),
            _player_row("russia-enemy", "Ranol", 1, "Russia", 100),
            _player_row("russia-enemy", "Enemy", 2, "Germany", 700),
            _player_row("russia-enemy", "Ally", 1, "USA", 900),
            _player_row("other-player", "Other", 1, "Germany", 10000),
            _player_row("other-player", "Other enemy", 2, "Germany", 0),
        ]
    )

    figure = create_heatmap_country_team_score_delta(
        performance_df,
        player_name="Ranol",
    )

    assert figure is not None
    br_index = list(figure.data[0].x).index("4.0")
    germany_index = _country_row_index(figure, "Germany")
    assert figure.data[0].z[germany_index][br_index] == 250
    assert figure.data[0].text[germany_index][br_index] == "250.0"
    assert "Italy" not in figure.data[0].y

    hover = figure.data[0].customdata[germany_index][br_index]
    assert "Match BR: 4.0" in hover
    assert "Author BR" not in hover
    assert "USA: 50% (2 replays)" in hover
    assert "Russia: 50% (2 replays)" in hover
    assert "Score delta (allies - enemies): 250.0" in hover
    assert "Author played as USA: 400.0" in hover
    assert "Author played as Russia: 100.0" in hover
    assert "+250.0" not in hover
    assert "1 allied/1 enemy players across 1/1 replays" in hover

    trace_by_name = {trace.name: trace for trace in figure.data}
    assert trace_by_name["Author played as USA"].z[germany_index][br_index] == 400
    assert trace_by_name["Author played as Russia"].z[germany_index][br_index] == 100
    assert [button.label for button in figure.layout.updatemenus[0].buttons] == [
        "All author nations",
        "Author played as Russia",
        "Author played as USA",
    ]
    assert {trace.textfont.color for trace in figure.data} == {"white"}
    assert list(figure.layout.yaxis.categoryarray) == sorted(figure.data[0].y)
    assert figure.layout.yaxis.autorange == "reversed"
    assert figure.layout.margin.t == 150
    assert figure.layout.margin.b == 140
    assert figure.layout.xaxis.title.standoff == 20
    assert figure.layout.yaxis.title.standoff == 20
    title_annotation = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Country Score Difference:" in annotation.text
    )
    assert "Author nations played" not in title_annotation
    assert "Replays: 4" in title_annotation
    assert "Author replays" not in title_annotation
    assert "Min replays per side: 1" in title_annotation


def test_country_team_heatmap_groups_all_scores_by_match_br(
    allow_small_replay_counts,
):
    performance_df = pd.DataFrame(
        [
            _player_row("match", "Ranol", 1, "USA", 100),
            _player_row("match", "Ally", 1, "Germany", 1000),
            _player_row("match", "Enemy", 2, "Germany", 600),
            _player_row(
                "match",
                "Higher player BR",
                1,
                "Germany",
                100000,
                battle_rating=5.0,
                replay_battle_rating=4.0,
            ),
        ]
    )

    figure = create_heatmap_country_team_score_delta(
        performance_df,
        player_name="Ranol",
    )

    assert figure is not None
    germany_index = _country_row_index(figure, "Germany")
    assert figure.data[0].z[germany_index][0] == 49900


def test_country_team_heatmap_uses_match_battle_rating_for_each_match(
    allow_small_replay_counts,
):
    performance_df = pd.DataFrame(
        [
            _player_row("low-br", "Ranol", 1, "USA", 100, replay_battle_rating=4.0),
            _player_row("low-br", "Ally", 1, "Germany", 1000, replay_battle_rating=4.0),
            _player_row("low-br", "Enemy", 2, "Germany", 600, replay_battle_rating=4.0),
            _player_row(
                "high-br",
                "Ranol",
                1,
                "USA",
                100,
                replay_battle_rating=5.0,
            ),
            _player_row(
                "high-br",
                "Ally",
                1,
                "Germany",
                500,
                replay_battle_rating=5.0,
            ),
            _player_row(
                "high-br",
                "Enemy",
                2,
                "Germany",
                1000,
                replay_battle_rating=5.0,
            ),
        ]
    )

    figure = create_heatmap_country_team_score_delta(
        performance_df,
        player_name="Ranol",
    )

    assert figure is not None
    germany_index = _country_row_index(figure, "Germany")
    br_indexes = {label: index for index, label in enumerate(figure.data[0].x)}
    assert figure.data[0].z[germany_index][br_indexes["4.0"]] == 400
    assert figure.data[0].z[germany_index][br_indexes["5.0"]] == -500


def test_country_team_heatmap_returns_none_without_author_match_data(capsys):
    performance_df = pd.DataFrame([_player_row("match", "Other", 1, "USA", 100)])

    figure = create_heatmap_country_team_score_delta(
        performance_df,
        player_name="Ranol",
    )

    assert figure is None
    assert "No valid replay sessions found for player Ranol" in capsys.readouterr().out


def test_country_team_heatmap_uses_actual_score_delta_extremes_for_scale(
    allow_small_replay_counts,
):
    performance_df = pd.DataFrame(
        [
            _player_row("match-1", "Ranol", 1, "USA", 100),
            _player_row("match-1", "Germany ally", 1, "Germany", 1000),
            _player_row("match-1", "Germany enemy", 2, "Germany", 600),
            _player_row(
                "match-2",
                "Ranol",
                1,
                "USA",
                100,
                replay_battle_rating=5.0,
            ),
            _player_row(
                "match-2",
                "Germany ally",
                1,
                "Germany",
                500,
                replay_battle_rating=5.0,
            ),
            _player_row(
                "match-2",
                "Germany enemy",
                2,
                "Germany",
                1000,
                replay_battle_rating=5.0,
            ),
        ]
    )

    figure = create_heatmap_country_team_score_delta(
        performance_df,
        player_name="Ranol",
    )

    assert figure is not None
    assert figure.data[0].zmin == -500
    assert figure.data[0].zmax == 400
    assert figure.data[0].zmid is None
    assert all(trace.zmin == -500 for trace in figure.data)
    assert all(trace.zmax == 400 for trace in figure.data)
    assert list(figure.data[0].colorscale) == list(PLOTLY_COLOR_SCALE)
    assert np.isfinite(figure.data[0].z[0][0])


def test_country_team_heatmap_filters_cells_below_five_replays_per_side():
    rows = []
    for country, replay_count in (("France", 4), ("Germany", 5)):
        for team in (1, 2):
            for replay_index in range(replay_count):
                session_id = f"{country}-{team}-{replay_index}"
                score = (
                    10000
                    if country == "France" and team == 1
                    else 0 if country == "France" else 1000 if team == 1 else 600
                )
                rows.extend(
                    [
                        _player_row(session_id, "Ranol", 1, "USA", 100),
                        _player_row(
                            session_id,
                            f"{country} player {replay_index}",
                            team,
                            country,
                            score,
                        ),
                    ]
                )

    figure = create_heatmap_country_team_score_delta(
        pd.DataFrame(rows),
        player_name="Ranol",
    )

    assert figure is not None
    assert list(figure.data[0].y) == ["Germany"]
    assert figure.data[0].z[0][0] == 400
    assert figure.data[0].zmin == 380
    assert figure.data[0].zmax == 420
    title_annotation = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Country Score Difference:" in annotation.text
    )
    assert "Min replays per side: 5" in title_annotation
