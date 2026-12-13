from typing import Optional

import pandas as pd
import plotly.graph_objects as go

from src.common.enums import Country
from src.replay_data_explorer.graphs.boosters.booster_performance_shared import (
    _analyze_booster_dose_response,
    _create_booster_dose_response_figure,
    _create_booster_performance_figure,
)
from src.replay_data_explorer.services import BoosterService


def create_line_br_delta_with_boosters(
    player_performance_df: pd.DataFrame,
    player_name: Optional[str] = None,
    match_history_df: Optional[pd.DataFrame] = None,
    country_filters: Optional[list[Country]] = None,
    *,
    booster_service: BoosterService,
) -> go.Figure | None:
    """Create the player's normalized BR-delta time series with booster annotations."""
    return _create_booster_performance_figure(
        player_performance_df,
        "battle_rating_delta",
        player_name,
        match_history_df,
        country_filters,
        booster_service=booster_service,
    )


def analyze_br_delta_with_boosters(
    player_performance_df: pd.DataFrame,
    match_history_df: Optional[pd.DataFrame] = None,
    *,
    booster_service: BoosterService,
) -> pd.DataFrame | None:
    """Estimate adjusted BR-delta differences by effective booster strength."""
    return _analyze_booster_dose_response(
        player_performance_df,
        "battle_rating_delta",
        match_history_df,
        booster_service=booster_service,
    )


def create_br_delta_booster_dose_response(
    player_performance_df: pd.DataFrame,
    match_history_df: Optional[pd.DataFrame] = None,
    *,
    booster_service: BoosterService,
    player_name: Optional[str] = None,
    country_filters: Optional[list[Country]] = None,
) -> go.Figure | None:
    """Plot normalized BR-delta distributions by effective booster strength."""
    return _create_booster_dose_response_figure(
        player_performance_df,
        "battle_rating_delta",
        player_name=player_name,
        match_history_df=match_history_df,
        country_filters=country_filters,
        booster_service=booster_service,
    )
