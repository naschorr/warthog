import json
import sys
import os
import datetime
from functools import wraps
from pathlib import Path
from collections import Counter, OrderedDict, defaultdict
from typing import Callable, Optional, ParamSpec
from enum import Enum

# Import third-party libraries
import pandas as pd
import numpy as np

# Import Plotly for interactive visualizations
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import plotly.offline as pyo
from plotly.subplots import make_subplots

# Import project modules
from src.replay_data_explorer.services import BattleRatingTierDisplayBuilder
from confiddle import (
    Confiddle,
    ConfiddleConfigModel,
    JsonProviderConfig,
    ProviderConfigModel,
)
from src.common.configuration import WarthogConfig
from src.common.utilities import get_root_directory
from src.common.enums import BattleType, Country, VehicleType
from src.common.models.vehicle_models import Vehicle
from src.common.factories import ServiceFactory
from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.services import (
    BattleRatingTierClassifier,
    DataFilterer,
    DataLoaders,
    TitleBuilder,
)
from src.replay_data_explorer.common import hex_to_rgba
from src.replay_data_explorer.configuration.graph_configuration import *

pio.templates[PLOTLY_BASE_TEMPLATE_NAME] = go.layout.Template(
    layout=PLOTLY_BASE_LAYOUT,
    data={"heatmap": [go.Heatmap(colorscale=PLOTLY_COLOR_SCALE)]},
)
pio.templates.default = PLOTLY_BASE_TEMPLATE_NAME

P = ParamSpec("P")
_PLOT_TITLE_TOP_CLEARANCE = 40
_PLOT_TITLE_HEIGHT_WITH_SUBTITLE = 36
_PLOT_TITLE_HEIGHT = 18


def apply_shared_graph_spacing(figure: go.Figure) -> None:
    figure.for_each_xaxis(
        lambda axis: axis.update(
            automargin=True,
            title={"standoff": PLOTLY_AXIS_TITLE_STANDOFF},
        )
    )
    figure.for_each_yaxis(
        lambda axis: axis.update(
            automargin=True,
            title={"standoff": PLOTLY_AXIS_TITLE_STANDOFF},
        )
    )

    top_margin = figure.layout.margin.t
    bottom_margin = figure.layout.margin.b
    figure.update_layout(
        margin={
            "t": max(
                top_margin if top_margin is not None else PLOTLY_BASE_TOP_MARGIN,
                PLOTLY_BASE_TOP_MARGIN,
            ),
            "b": max(
                (
                    bottom_margin
                    if bottom_margin is not None
                    else PLOTLY_BASE_BOTTOM_MARGIN
                ),
                PLOTLY_BASE_BOTTOM_MARGIN,
            ),
        }
    )


def _get_visible_plot_title_y(
    figure: go.Figure,
    title: str,
    top_clearance: Optional[int] = None,
) -> float:
    top_margin = figure.layout.margin.t or PLOTLY_BASE_TOP_MARGIN
    bottom_margin = figure.layout.margin.b or PLOTLY_BASE_BOTTOM_MARGIN
    figure_height = figure.layout.height or 450
    plot_height = figure_height - top_margin - bottom_margin
    if plot_height <= 0:
        raise ValueError(
            "Figure height must exceed its top and bottom margins to place the title"
        )

    title_height = (
        _PLOT_TITLE_HEIGHT_WITH_SUBTITLE if "<br>" in title else _PLOT_TITLE_HEIGHT
    )
    title_top_clearance = (
        _PLOT_TITLE_TOP_CLEARANCE
        if top_clearance is None
        else top_clearance
    )
    return 1 + (top_margin - title_height - title_top_clearance) / plot_height


def add_visible_plot_title(
    figure: go.Figure,
    title: str,
    *,
    top_clearance: Optional[int] = None,
) -> None:
    apply_shared_graph_spacing(figure)
    figure.update_layout(title_text="")
    figure.add_annotation(
        x=0.5,
        y=_get_visible_plot_title_y(figure, title, top_clearance),
        xref="paper",
        yref="paper",
        text=title,
        showarrow=False,
        font=dict(size=16),
        xanchor="center",
        yanchor="bottom",
        align="center",
    )


def ensure_visible_plot_title(
    graph_factory: Callable[P, Optional[go.Figure]],
) -> Callable[P, Optional[go.Figure]]:
    @wraps(graph_factory)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Optional[go.Figure]:
        figure = graph_factory(*args, **kwargs)
        if figure is None:
            return None

        title = figure.layout.title.text
        if not title:
            apply_shared_graph_spacing(figure)
            return figure

        add_visible_plot_title(figure, title)
        return figure

    return wrapper


def get_battle_rating_axis_options(battle_ratings: pd.Series) -> dict[str, object]:
    """Return shared BR ticks and half-step padding for numeric BR axes."""
    values = pd.to_numeric(battle_ratings, errors="raise").dropna()
    battle_ratings = sorted({round(float(value), 1) for value in values})
    if not battle_ratings:
        raise ValueError("At least one battle rating is required to configure the axis")

    return {
        "range": [
            round(battle_ratings[0] - BATTLE_RATING_AXIS_PADDING, 2),
            round(battle_ratings[-1] + BATTLE_RATING_AXIS_PADDING, 2),
        ],
        "tickmode": "array",
        "tickvals": battle_ratings,
        "ticktext": [f"{battle_rating:.1f}" for battle_rating in battle_ratings],
        "tickangle": 45 if len(battle_ratings) > 10 else 0,
    }


def get_battle_rating_category_axis_options(
    battle_ratings: list[float],
) -> dict[str, object]:
    """Keep the first and last BR heatmap cells fully visible."""
    if not battle_ratings:
        raise ValueError("At least one battle rating is required to configure the axis")

    return {
        "type": "category",
        "range": [-0.5, len(battle_ratings) - 0.5],
    }


def filter_to_replay_br_ceiling(
    df: pd.DataFrame, battle_rating_column: str
) -> tuple[pd.DataFrame, Optional[float]]:
    """Keep rows where the plotted BR does not exceed that row's replay BR."""
    if "battle_rating" not in df.columns:
        raise ValueError("DataFrame must include replay battle_rating")
    if battle_rating_column not in df.columns:
        raise ValueError(f"DataFrame must include {battle_rating_column}")

    replay_brs = pd.to_numeric(df["battle_rating"], errors="raise")
    player_brs = pd.to_numeric(df[battle_rating_column], errors="raise")
    valid_rows = (
        replay_brs.notna()
        & (replay_brs > 0)
        & player_brs.notna()
        & (player_brs <= replay_brs)
    )
    if not valid_rows.any():
        return df.iloc[0:0].copy(), None

    max_replay_br = float(replay_brs.loc[valid_rows].max())
    return df.loc[valid_rows].copy(), max_replay_br


def get_br_limited_graph_data(
    performance_df: pd.DataFrame,
    columns: list[str],
    *,
    battle_rating_column: str,
    require_valid_br_delta: bool = False,
) -> tuple[pd.DataFrame, Optional[float]]:
    """Select graph-required columns and apply the shared BR and delta limits."""
    required_columns = list(
        dict.fromkeys(["battle_rating", battle_rating_column, *columns])
    )
    if require_valid_br_delta and "player.battle_rating_delta" not in required_columns:
        required_columns.append("player.battle_rating_delta")

    missing_columns = [
        column for column in required_columns if column not in performance_df.columns
    ]
    if missing_columns:
        raise ValueError(
            f"Performance data is missing required columns: {missing_columns}"
        )

    graph_df = performance_df.loc[:, required_columns].copy()
    graph_df, _ = filter_to_replay_br_ceiling(graph_df, battle_rating_column)
    if require_valid_br_delta:
        graph_df = graph_df[graph_df["player.battle_rating_delta"] <= 0.0]
    if "player.country" in required_columns:
        graph_df = filter_to_country_graph_rows(graph_df)
    if graph_df.empty:
        return graph_df, None

    max_replay_br = float(
        pd.to_numeric(graph_df["battle_rating"], errors="raise").max()
    )
    return graph_df, max_replay_br


def filter_to_country_graph_rows(
    graph_df: pd.DataFrame, *, country_column: str = "player.country"
) -> pd.DataFrame:
    """Keep rows with a valid string country label for country-grouped graphs."""
    if country_column not in graph_df.columns:
        raise ValueError(f"DataFrame must include {country_column}")

    countries = graph_df[country_column].map(
        lambda value: value.value if isinstance(value, Country) else value
    )
    valid_countries = countries.map(
        lambda value: isinstance(value, str)
        and bool(value.strip())
        and value.strip().casefold() not in {"none", "nan"}
    )
    filtered_df = graph_df.loc[valid_countries].copy()
    filtered_df[country_column] = countries.loc[valid_countries].str.strip()
    return filtered_df


def get_player_br_limited_graph_data(
    performance_df: pd.DataFrame,
    columns: list[str],
    *,
    battle_rating_column: str,
    require_valid_br_delta: bool = False,
) -> tuple[pd.DataFrame, Optional[float]]:
    """Select player graph data and return its maximum observed player BR."""
    graph_df, _ = get_br_limited_graph_data(
        performance_df,
        columns,
        battle_rating_column=battle_rating_column,
        require_valid_br_delta=require_valid_br_delta,
    )

    if graph_df.empty:
        return graph_df, None

    max_player_br = float(
        pd.to_numeric(graph_df[battle_rating_column], errors="raise").max()
    )
    return graph_df, max_player_br


# Initialize configuration
_confiddle = Confiddle(
    ConfiddleConfigModel(
        app=ProviderConfigModel(
            json_file_provider=JsonProviderConfig(
                directory_path=get_root_directory() / "src"
            )
        )
    )
)
_warthog_config = _confiddle.load_config(WarthogConfig)
config = _warthog_config.replay_data_explorer_config

# Initialize replay_data_grabber services
service_factory = ServiceFactory(_warthog_config)
vehicle_service = service_factory.get_vehicle_service()
replay_manager_service = service_factory.get_replay_manager_service()

# Initialize replay_data_explorer services and utility functions
battle_rating_tier_classifier = BattleRatingTierClassifier()
battle_rating_tier_display_builder = BattleRatingTierDisplayBuilder()
data_filterer = DataFilterer()
data_loaders = DataLoaders(replay_manager_service)
title_builder = TitleBuilder()
