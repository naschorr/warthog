from datetime import datetime
import importlib

import pandas as pd

from src.common.enums import Country
from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.graphs.initialization import (
    get_br_limited_graph_data,
    get_battle_rating_axis_options,
    get_battle_rating_category_axis_options,
    get_player_br_limited_graph_data,
)
from src.replay_data_explorer.graphs.player.heatmap_br_delta_by_country_and_br import (
    create_heatmap_br_delta_by_country_and_br,
)
from src.replay_data_explorer.graphs.player.heatmap_score_by_country_and_br import (
    create_heatmap_score_by_country_and_br,
)
from src.replay_data_explorer.graphs.all_player.heatmap_score_by_country_and_br import (
    create_heatmap_score_by_country_and_br as create_all_player_heatmap_score_by_country_and_br,
)
from src.replay_data_explorer.graphs.player.heatmap_winrate_by_country_and_br import (
    create_heatmap_winrate_by_country_and_br,
)
from src.replay_data_explorer.graphs.tier.heatmap_tier_frequency_by_country_and_single_player_br import (
    create_heatmap_tier_frequency_by_country_and_single_player_br,
)
from src.replay_data_explorer.graphs.player.scatter_score_vs_team_mean import create_scatter_score_vs_team_mean
from src.replay_data_explorer.graphs.squad.bar_squad_tier_distribution import (
    create_bar_squad_tier_distribution,
)
from src.replay_data_explorer.graphs.tier.bar_tier_frequency_vs_br import create_bar_tier_frequency_vs_br
from src.replay_data_explorer.graphs.tier.bar_tier_frequency_vs_country import (
    create_bar_tier_frequency_vs_country,
)
from src.replay_data_explorer.graphs.tier.pie_tier_frequency import create_pie_tier_frequency


def test_br_limited_graph_data_filters_invalid_countries_when_requested() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.country": Country.USA,
                "session_id": "enum-country",
            },
            {
                "battle_rating": 4.0,
                "player.battle_rating": 4.0,
                "player.country": " Germany ",
                "session_id": "trimmed-country",
            },
            {
                "battle_rating": 5.0,
                "player.battle_rating": 5.0,
                "player.country": None,
                "session_id": "missing-country",
            },
            {
                "battle_rating": 6.0,
                "player.battle_rating": 6.0,
                "player.country": 7.0,
                "session_id": "invalid-country",
            },
        ]
    )

    country_df, max_country_replay_br = get_br_limited_graph_data(
        performance_df,
        ["session_id", "player.country"],
        battle_rating_column="player.battle_rating",
    )
    all_rows_df, _ = get_br_limited_graph_data(
        performance_df,
        ["session_id"],
        battle_rating_column="player.battle_rating",
    )

    assert country_df["session_id"].tolist() == ["enum-country", "trimmed-country"]
    assert country_df["player.country"].tolist() == ["USA", "Germany"]
    assert max_country_replay_br == 4.0
    assert all_rows_df["session_id"].tolist() == [
        "enum-country",
        "trimmed-country",
        "missing-country",
        "invalid-country",
    ]


def test_graph_data_uses_each_replay_br_and_only_selects_required_columns() -> None:
    def make_row(
        session_id: str, replay_br: float, player_br: float, author_br: float
    ) -> dict[str, object]:
        return {
            "session_id": session_id,
            "battle_rating": replay_br,
            "author": {"battle_rating": author_br},
            "player.battle_rating": player_br,
            "player.battle_rating_delta": round(player_br - replay_br, 2),
            "player.country": "Germany",
        }

    performance_df = pd.DataFrame(
        [
            make_row(
                "session-normal", replay_br=9.3, player_br=9.3, author_br=9.3
            ),
            make_row(
                "session-player-above-replay",
                replay_br=5.0,
                player_br=5.3,
                author_br=9.3,
            ),
            make_row(
                "session-replay-above-author",
                replay_br=10.0,
                player_br=9.3,
                author_br=9.3,
            ),
            make_row(
                "session-squadmate-lower-br",
                replay_br=14.7,
                player_br=10.3,
                author_br=9.3,
            ),
        ]
    )

    graph_df, max_replay_br = get_br_limited_graph_data(
        performance_df,
        ["session_id", "player.country"],
        battle_rating_column="player.battle_rating",
    )

    assert graph_df["session_id"].tolist() == [
        "session-normal",
        "session-replay-above-author",
        "session-squadmate-lower-br",
    ]
    assert max_replay_br == 14.7
    assert "author" not in graph_df.columns

    valid_delta_df, max_valid_delta_replay_br = get_br_limited_graph_data(
        performance_df,
        ["session_id", "player.country"],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )
    assert valid_delta_df["session_id"].tolist() == [
        "session-normal",
        "session-replay-above-author",
        "session-squadmate-lower-br",
    ]
    assert max_valid_delta_replay_br == 14.7

    player_performance_df = performance_df[
        performance_df["session_id"] != "session-replay-above-author"
    ]
    player_graph_df, max_player_br = get_player_br_limited_graph_data(
        player_performance_df,
        ["session_id", "player.country"],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )
    assert player_graph_df["session_id"].tolist() == [
        "session-normal",
        "session-squadmate-lower-br",
    ]
    assert max_player_br == 10.3


def test_br_axis_preserves_decimal_endpoints_and_adds_edge_padding() -> None:
    axis_options = get_battle_rating_axis_options(pd.Series([1.0, 3.0, 9.3]))
    category_options = get_battle_rating_category_axis_options([1.0, 9.3])

    assert axis_options["range"] == [0.85, 9.45]
    assert axis_options["tickvals"] == [1.0, 3.0, 9.3]
    assert axis_options["ticktext"] == ["1.0", "3.0", "9.3"]
    assert category_options["range"] == [-0.5, 1.5]


def test_player_graph_axes_extend_to_player_br() -> None:
    player_rows = []
    teammate_rows = []
    for index, (player_br, replay_br) in enumerate(((8.7, 9.7), (9.3, 10.3))):
        session_id = f"session-{index}"
        player_rows.append(
            {
                "session_id": session_id,
                "battle_rating": replay_br,
                "author": {"battle_rating": 9.3},
                "status": "success",
                "start_time": datetime(2026, 1, index + 1),
                "player.username": "Ranol",
                "player.country": "Germany",
                "player.team": 1,
                "player.battle_rating": player_br,
                "player.battle_rating_delta": -1.0,
                "player.tier_status": BattleRatingTier.UPTIER.value,
                "player.score": 1000 + index * 100,
            }
        )
        teammate_rows.append(
            {
                "session_id": session_id,
                "player.username": f"teammate-{index}",
                "player.team": 1,
                "player.score": 800,
            }
        )
    player_rows.append(
        {
            "session_id": "low-player-br-replay",
            "battle_rating": 14.7,
            "author": {"battle_rating": 9.3},
            "status": "success",
            "start_time": datetime(2026, 1, 3),
            "player.username": "Ranol",
            "player.country": "Germany",
            "player.team": 1,
            "player.battle_rating": 1.3,
            "player.battle_rating_delta": -13.4,
            "player.tier_status": BattleRatingTier.UPTIER.value,
            "player.score": 500,
        }
    )
    teammate_rows.append(
        {
            "session_id": "low-player-br-replay",
            "player.username": "teammate-low-br",
            "player.team": 1,
            "player.score": 800,
        }
    )

    player_df = pd.DataFrame(player_rows)
    global_df = pd.concat([player_df, pd.DataFrame(teammate_rows)], ignore_index=True)

    score_vs_br_module = importlib.import_module(
        "src.replay_data_explorer.graphs.player.scatter_score_vs_br"
    )

    score_vs_br = score_vs_br_module.create_scatter_score_vs_br(player_df, global_df)

    relative_score = create_scatter_score_vs_team_mean(player_df, global_df)
    tier_frequency = create_bar_tier_frequency_vs_br(player_df)
    score_heatmap = create_heatmap_score_by_country_and_br(player_df)
    winrate_heatmap = create_heatmap_winrate_by_country_and_br(player_df)
    br_delta_heatmap = create_heatmap_br_delta_by_country_and_br(player_df)

    assert score_vs_br.layout.xaxis.range == (1.15, 9.45)
    assert score_vs_br.layout.xaxis.title.text == "Player Battle Rating"
    assert relative_score.layout.xaxis.range == (1.15, 9.45)
    assert tier_frequency.layout.xaxis.range == (1.15, 9.45)
    assert list(score_vs_br.layout.xaxis.tickvals) == [1.3, 8.7, 9.3]
    assert list(score_vs_br.layout.xaxis.ticktext) == ["1.3", "8.7", "9.3"]
    score_hover_row = next(
        row
        for trace in score_vs_br.data
        if trace.customdata is not None
        for row in trace.customdata
        if row[6] == "session-1"
    )
    assert score_hover_row[2] == 9.3
    assert score_hover_row[3] == 10.3
    assert score_hover_row[4] == 800
    assert list(tier_frequency.layout.xaxis.tickvals) == [1.3, 8.7, 9.3]
    assert list(score_heatmap.data[0].x) == ["1.3", "8.7", "9.3"]
    assert score_heatmap.layout.xaxis.range == (-0.5, 2.5)
    assert list(winrate_heatmap.data[0].x) == ["1.3", "8.7", "9.3"]
    assert list(br_delta_heatmap.data[0].x) == ["1.3", "8.7", "9.3"]


def test_all_player_score_heatmap_ignores_rows_without_valid_country() -> None:
    player_rows = [
        {
            "battle_rating": 3.0,
            "player.battle_rating": 3.0,
            "player.country": "USA",
            "player.username": f"player-{index}",
            "player.score": 1000,
        }
        for index in range(10)
    ]
    player_rows.extend(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.country": None,
                "player.username": "no-country",
                "player.score": 10000,
            },
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.country": 7.0,
                "player.username": "invalid-country",
                "player.score": 10000,
            },
        ]
    )

    figure = create_all_player_heatmap_score_by_country_and_br(
        pd.DataFrame(player_rows)
    )

    assert figure is not None
    assert list(figure.data[0].y) == ["USA"]
    assert figure.data[0].z[0][0] == 1000


def test_tier_frequency_by_country_ignores_rows_without_valid_country() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.battle_rating_delta": 0.0,
                "player.country": "USA",
                "player.tier_status": BattleRatingTier.UPTIER.value,
            },
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.battle_rating_delta": 0.0,
                "player.country": None,
                "player.tier_status": BattleRatingTier.DOWNTIER.value,
            },
        ]
    )

    figure = create_bar_tier_frequency_vs_country(performance_df)

    assert figure is not None
    assert {country for trace in figure.data for country in trace.x} == {"USA"}


def test_player_winrate_heatmap_notes_battle_count_difference() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.battle_rating_delta": 0.0,
                "player.country": "USA",
                "status": status,
            }
            for status in ("success", "left")
        ]
    )

    figure = create_heatmap_winrate_by_country_and_br(
        performance_df,
        player_name="Ranol",
        min_appearances=1,
    )

    assert figure is not None
    note = next(
        annotation
        for annotation in figure.layout.annotations
        if "Win rate excludes left-early battles" in annotation.text
    )
    assert "tier frequency excludes battles without a tier status" in note.text
    assert "totals may differ" in note.text
    assert "<br>" not in note.text
    assert note.y <= -0.28
    assert figure.layout.margin.b >= 135


def test_author_tier_frequency_heatmap_uses_author_rows_and_player_br_ceiling() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "session_id": f"valid-{index}",
                "battle_rating": 4.3,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": -0.3,
                "player.username": "Ranol",
                "player.country": "Germany",
                "player.tier_status": tier.value,
            }
            for index, tier in enumerate(
                [
                    BattleRatingTier.UPTIER,
                    BattleRatingTier.BALANCED,
                    BattleRatingTier.DOWNTIER,
                ]
            )
        ]
        + [
            {
                "session_id": "above-replay-br",
                "battle_rating": 4.0,
                "player.battle_rating": 4.3,
                "player.battle_rating_delta": 0.3,
                "player.username": "Ranol",
                "player.country": "Germany",
                "player.tier_status": BattleRatingTier.UPTIER.value,
            },
            {
                "session_id": "other-player",
                "battle_rating": 4.3,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": -0.3,
                "player.username": "OtherPlayer",
                "player.country": "Germany",
                "player.tier_status": BattleRatingTier.BALANCED.value,
            },
        ]
    )

    figure = create_heatmap_tier_frequency_by_country_and_single_player_br(
        performance_df,
        player_name="Ranol",
        min_appearances=1,
    )

    assert figure is not None
    pie_traces = [trace for trace in figure.data if trace.type == "pie"]
    assert len(pie_traces) == 1
    assert sum(pie_traces[0].values) == 3
    assert all("Germany" in text for text in pie_traces[0].hovertext)
    assert all("Player: Ranol" in text for text in pie_traces[0].hovertext)
    assert all("Battles: 1" in text for text in pie_traces[0].hovertext)
    assert all("Players:" not in text for text in pie_traces[0].hovertext)
    assert any("Player: Ranol" in annotation.text for annotation in figure.layout.annotations)
    assert any("Battles: 3" in annotation.text for annotation in figure.layout.annotations)
    assert all(
        "Max Player BR" not in annotation.text
        for annotation in figure.layout.annotations
    )


def test_player_country_br_heatmaps_filter_sparse_cells_and_show_minimum() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.battle_rating_delta": delta,
                "player.country": country,
                "player.score": score,
                "player.tier_status": BattleRatingTier.UPTIER.value,
                "status": status,
            }
            for country, delta, score, status in [
                ("USA", 0.0, 100, "success"),
                ("USA", -0.3, 300, "failure"),
                ("Germany", 0.0, 1000, "success"),
            ]
        ]
    )

    figures = [
        create_heatmap_score_by_country_and_br(
            performance_df, min_appearances=2
        ),
        create_heatmap_winrate_by_country_and_br(
            performance_df, min_appearances=2
        ),
        create_heatmap_br_delta_by_country_and_br(
            performance_df, min_appearances=2
        ),
    ]

    for figure in figures:
        assert figure is not None
        countries = list(figure.data[0].y)
        sparse_country_index = countries.index("Germany")
        populated_country_index = countries.index("USA")
        assert any(
            "Min Appearances: 2" in annotation.text
            for annotation in figure.layout.annotations
        )
        assert pd.isna(figure.data[0].z[sparse_country_index][0])
        assert (
            "Insufficient data (< 2 appearances)"
            in figure.data[0].customdata[sparse_country_index][0]
        )

    assert figures[0].data[0].z[populated_country_index][0] == 200
    assert figures[1].data[0].z[populated_country_index][0] == 50
    assert figures[2].data[0].z[populated_country_index][0] == -0.15


def test_tier_frequency_pie_ignores_player_brs_above_replay_br() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 4.3,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": -0.3,
                "player.tier_status": BattleRatingTier.UPTIER.value,
            },
            {
                "battle_rating": 4.0,
                "player.battle_rating": 4.3,
                "player.battle_rating_delta": 0.3,
                "player.tier_status": BattleRatingTier.DOWNTIER.value,
            },
        ]
    )

    figure = create_pie_tier_frequency(performance_df)

    assert figure is not None
    assert sum(figure.data[0].values) == 1
    assert figure.data[0].labels == ("Uptier",)


def test_squad_tier_distribution_ignores_player_brs_above_replay_br() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "session_id": "valid",
                "battle_rating": 4.3,
                "player.username": "Ranol",
                "player.team": 1,
                "player.squad": "",
                "player.auto_squad": False,
                "player.battle_rating": 4.0,
                "player.battle_rating_delta": -0.3,
                "player.tier_status": BattleRatingTier.UPTIER.value,
            },
            {
                "session_id": "invalid",
                "battle_rating": 4.0,
                "player.username": "Ranol",
                "player.team": 1,
                "player.squad": "",
                "player.auto_squad": False,
                "player.battle_rating": 4.3,
                "player.battle_rating_delta": 0.3,
                "player.tier_status": BattleRatingTier.DOWNTIER.value,
            },
        ]
    )

    figure = create_bar_squad_tier_distribution(performance_df, player_name="Ranol")

    assert figure is not None
    assert any(
        "Battles: 1" in annotation.text for annotation in figure.layout.annotations
    )
    assert sum(trace.y[0] for trace in figure.data) == 100
