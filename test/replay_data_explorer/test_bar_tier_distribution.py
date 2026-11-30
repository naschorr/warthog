from datetime import datetime

import pandas as pd

from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.graphs.tier.bar_tier_distribution import (
    create_bar_tier_distribution,
)


def test_tier_distribution_legend_matches_bar_colors_and_normalized_axis() -> None:
    performance_df = pd.DataFrame(
        [
            {
                "battle_rating": 3.0,
                "player.battle_rating": 3.0,
                "player.battle_rating_delta": 0.0,
                "player.country": "USA",
                "player.tier_status": BattleRatingTier.DOWNTIER.value,
                "start_time": datetime(2026, 1, 1),
            },
            {
                "battle_rating": 3.0,
                "player.battle_rating": 2.5,
                "player.battle_rating_delta": -0.5,
                "player.country": "Germany",
                "player.tier_status": BattleRatingTier.BALANCED.value,
                "start_time": datetime(2026, 1, 2),
            },
            {
                "battle_rating": 3.0,
                "player.battle_rating": 2.0,
                "player.battle_rating_delta": -1.0,
                "player.country": "USA",
                "player.tier_status": BattleRatingTier.UPTIER.value,
                "start_time": datetime(2026, 1, 3),
            },
        ]
    )

    figure = create_bar_tier_distribution(performance_df, player_name="Ranol")

    assert figure is not None
    assert [trace.name for trace in figure.data] == [
        "Downtier",
        "Balanced",
        "Uptier",
    ]
    assert figure.layout.legend.title.text == "Tier Status"
    assert figure.layout.yaxis.title.text == "Battle Rating Delta (Normalized)"
    assert [trace.y[0] for trace in figure.data] == [0.5, 0.0, -0.5]
