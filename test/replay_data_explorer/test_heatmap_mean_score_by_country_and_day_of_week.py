from datetime import datetime

import pandas as pd

from src.replay_data_explorer.graphs.all_player.heatmap_mean_score_by_country_and_day_of_week import (
    create_heatmap_mean_score_by_country_and_day_of_week,
)


def test_mean_score_heatmap_groups_by_queue_start_day_and_masks_sparse_cells() -> None:
    rows = []
    groups = [
        ("Germany", "sunday", datetime(2026, 1, 5, 0, 0), 10, 11),
        ("Germany", "monday", datetime(2026, 1, 5, 0, 30), 10, 31),
        ("USA", "tuesday", datetime(2026, 1, 6, 0, 30), 10, 51),
        ("France", "wednesday", datetime(2026, 1, 7, 0, 30), 9, 71),
    ]
    for country, label, start_time, count, score_start in groups:
        for index in range(count):
            rows.append(
                {
                    "session_id": f"{country}-{label}-{index // 2}",
                    "start_time": start_time,
                    "player.country": country,
                    "player.username": f"{country}-{label}-{index}",
                    "player.score": score_start + index,
                    "player.wait_time": 30 * 60 * 1000,
                }
            )

    figure = create_heatmap_mean_score_by_country_and_day_of_week(pd.DataFrame(rows))

    assert figure is not None
    heatmap = figure.data[0]
    assert list(heatmap.x) == [
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
        "Friday",
        "Saturday",
        "Sunday",
    ]
    assert list(heatmap.y) == ["USA", "Germany", "France"]
    assert heatmap.z[1][6] == 15.5
    assert heatmap.z[1][0] == 35.5
    assert heatmap.z[0][1] == 55.5
    assert pd.isna(heatmap.z[2][2])
    assert "Queue Start Day of Week: Sunday" in heatmap.customdata[1][6]
    assert "Average Score: 16" in heatmap.customdata[1][6]
    assert "Insufficient data (< 10 player appearances)" in heatmap.customdata[2][2]
    assert heatmap.colorbar.title.text == "Average Score"

    title = next(
        annotation.text
        for annotation in figure.layout.annotations
        if "Average Score by Country and Day of Week" in annotation.text
    )
    assert "20 replays with 39 players" in title
    assert "Timing" not in title
