from datetime import datetime

import pandas as pd
import pytest

from src.replay_data_explorer.graphs.all_player.heatmap_mean_score_by_country_and_queue_time import (
    create_heatmap_mean_score_by_country_and_queue_time,
)


def test_mean_score_heatmap_buckets_queue_start_time_without_br_filtering() -> None:
    rows = []
    for index in range(10):
        rows.append(
            {
                "session_id": f"germany-{index // 2}",
                "start_time": datetime(2026, 1, 1, 0, 30),
                "player.country": "Germany",
                "player.username": f"germany-{index}",
                "player.score": 11 + index,
                "player.wait_time": 30 * 60 * 1000,
                "battle_rating": 1.0,
                "player.battle_rating": 10.0,
            }
        )
        rows.append(
            {
                "session_id": f"germany-half-{index // 2}",
                "start_time": datetime(2026, 1, 1, 1, 0),
                "player.country": "Germany",
                "player.username": f"germany-half-{index}",
                "player.score": 31 + index,
                "player.wait_time": 30 * 60 * 1000,
                "battle_rating": 1.0,
                "player.battle_rating": 10.0,
            }
        )
        rows.append(
            {
                "session_id": f"usa-{index}",
                "start_time": datetime(2026, 1, 2, 0, 0),
                "player.country": "USA",
                "player.username": f"usa-{index}",
                "player.score": 21 + index,
                "player.wait_time": 30 * 60 * 1000,
                "battle_rating": 1.0,
                "player.battle_rating": 10.0,
            }
        )

    figure = create_heatmap_mean_score_by_country_and_queue_time(
        pd.DataFrame(rows)
    )

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == [
        f"{minutes // 60:02}:{minutes % 60:02}" for minutes in range(0, 1440, 30)
    ]
    assert list(heatmap.y) == ["USA", "Germany"]
    assert heatmap.z[1][0] == 15.5
    assert heatmap.z[1][1] == 35.5
    assert heatmap.z[0][47] == 25.5
    assert {"16", "36", "26"}.issubset(
        {annotation.text for annotation in figure.layout.annotations}
    )
    assert heatmap.colorbar.title.text == "Average Score"
    assert "Queue Start Time" in heatmap.customdata[1][0]
    assert "Average Score: 16" in heatmap.customdata[1][0]
    assert "5 replays with 10 players" in heatmap.customdata[1][0]
    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Average Score by Country" in annotation.text
    )
    assert "20 replays with 30 players" in title
    assert "Player-Replays" not in title
    assert "Unique Players" not in title


def test_mean_score_heatmap_masks_cells_below_minimum_appearances() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "session_id": f"session-{index}",
                "start_time": datetime(2026, 1, 1, 0, 30),
                "player.country": "Germany",
                "player.username": f"player-{index}",
                "player.score": 100,
                "player.wait_time": 30 * 60 * 1000,
            }
            for index in range(9)
        ]
    )

    figure = create_heatmap_mean_score_by_country_and_queue_time(performance_df)

    assert figure is not None
    assert pd.isna(figure.data[0].z[0][0])
    assert "Insufficient data (< 10 player appearances)" in figure.data[0].customdata[0][0]
    assert not any(annotation.text == "100" for annotation in figure.layout.annotations)


def test_mean_score_heatmap_filters_weekdays_weekends_and_defaults_to_all_days() -> None:
    rows = []
    for index in range(10):
        rows.append(
            {
                "session_id": f"weekday-{index // 2}",
                "start_time": datetime(2026, 1, 5, 0, 30),
                "player.country": "France",
                "player.username": f"weekday-player-{index}",
                "player.score": 100 + index,
                "player.wait_time": 30 * 60 * 1000,
            }
        )
        rows.append(
            {
                "session_id": f"weekend-{index // 2}",
                "start_time": datetime(2026, 1, 5, 0, 30),
                "player.country": "France",
                "player.username": f"weekend-player-{index}",
                "player.score": 200 + index,
                "player.wait_time": 60 * 60 * 1000,
            }
        )
    performance_df = pd.DataFrame(rows)

    weekdays_figure = create_heatmap_mean_score_by_country_and_queue_time(
        performance_df,
        day_filter="weekdays",
    )
    weekends_figure = create_heatmap_mean_score_by_country_and_queue_time(
        performance_df,
        day_filter="weekends",
    )
    all_days_figure = create_heatmap_mean_score_by_country_and_queue_time(
        performance_df
    )

    assert weekdays_figure is not None
    assert weekends_figure is not None
    assert all_days_figure is not None
    assert weekdays_figure.data[0].z[0][0] == 104.5
    assert weekends_figure.data[0].z[0][47] == 204.5
    assert all_days_figure.data[0].z[0][0] == 104.5
    assert all_days_figure.data[0].z[0][47] == 204.5

    for figure, day_label, count_summary in [
        (weekdays_figure, "Weekdays", "5 replays with 10 players"),
        (weekends_figure, "Weekends", "5 replays with 10 players"),
        (all_days_figure, "All Days", "10 replays with 20 players"),
    ]:
        title = next(
            annotation.text
            for annotation in figure.layout.annotations
            if "Average Score by Country" in annotation.text
        )
        assert day_label in title
        assert count_summary in title


def test_mean_score_heatmap_rejects_unknown_day_filter() -> None:
    with pytest.raises(ValueError, match="day_filter must be"):
        create_heatmap_mean_score_by_country_and_queue_time(
            pd.DataFrame(),
            day_filter="holidays",
        )
