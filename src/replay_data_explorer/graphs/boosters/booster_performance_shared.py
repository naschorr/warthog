"""Shared preparation and rendering for booster-specific graphs."""

from collections import OrderedDict, defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Literal, Optional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.common.enums import Country
from src.replay_data_explorer.graphs.initialization import (
    add_visible_plot_title,
    config,
    get_graph_width,
    title_builder,
)
from src.replay_data_explorer.services import BoosterService
from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_CONCLUSION_COLORS,
    PLOTLY_SINGLE_COLOR,
)

_ROLLING_WIN_WINDOW = 5
_BOOSTER_COLORS = {
    "research": (35, 105, 210),
    "silver_lions": (115, 115, 115),
}
_MIN_BOOSTER_BAND_HALF_WIDTH = timedelta(minutes=30)
_MAX_BOOSTER_BAND_HALF_WIDTH = timedelta(hours=6)
_BOOSTER_DISPLAY = {
    "research": "Research",
    "silver_lions": "Silver Lions",
}
_MINIMUM_BOOSTER_LEVEL_MATCHES = 5
_METRICS = (
    ("score", "Score", "Score", "Score with Active Boosters"),
    ("kd_ratio", "K/D", "Kills / deaths", "K/D Ratio with Active Boosters"),
    (
        "rolling_win_rate",
        "Win Rate (5-match rolling)",
        "Win rate (%)",
        "Win Rate with Active Boosters",
    ),
    (
        "battle_rating_delta",
        "BR Delta",
        "Battle Rating Delta (Normalized)",
        "Battle Rating Delta with Active Boosters",
    ),
)


def _count_kills(kills: object) -> int:
    if not isinstance(kills, dict):
        return 0

    fields = ("air", "ground", "naval", "ai_air", "ai_ground", "ai_naval")
    return sum(int(kills.get(field, 0) or 0) for field in fields)


def _count_deaths(deaths: object) -> int:
    if isinstance(deaths, dict):
        return int(deaths.get("total", 0) or 0)
    return int(deaths or 0)


def _booster_type_states(active_boosters: list) -> dict[str, dict]:
    grouped_boosters = defaultdict(list)
    for effective_booster in BoosterService.calculate_effective_boosters(
        active_boosters
    ):
        grouped_boosters[effective_booster.activation.type.value].append(
            effective_booster
        )

    states = {}
    for booster_type, effective_boosters in grouped_boosters.items():
        effective_boosters.sort(
            key=lambda item: (
                item.activation.audience.value,
                item.activation.amount_percent,
                item.activation.activation_timestamp.isoformat(),
            )
        )
        details = [
            (
                f"{item.activation.amount_percent}% nominal "
                f"({item.effective_amount_percent:g}% effective; "
                f"{item.activation.audience.value})"
            )
            for item in effective_boosters
        ]
        signature = tuple(
            (
                item.activation.activation_timestamp.isoformat(),
                item.activation.amount_percent,
                item.effective_amount_percent,
                item.activation.audience.value,
            )
            for item in effective_boosters
        )
        states[booster_type] = {
            "signature": signature,
            "effective_percent": sum(
                item.effective_amount_percent for item in effective_boosters
            ),
            "tooltip": (
                f"<b>{_BOOSTER_DISPLAY[booster_type]} booster</b><br>"
                + "<br>".join(details)
                + "<br>"
                + "Total effective bonus: "
                + f"{sum(item.effective_amount_percent for item in effective_boosters):g}%"
            ),
        }
    return states


def _active_booster_tooltip(active_boosters: list) -> str:
    states = _booster_type_states(active_boosters)
    if not states:
        return "No booster active"
    return "<br>".join(state["tooltip"] for state in states.values())


def _get_booster_regions(graph_df: pd.DataFrame) -> list[dict]:
    open_regions = {}
    completed_regions = []
    match_starts = [timestamp.to_pydatetime() for timestamp in graph_df["_start_time"]]

    for row_index, (_, row) in enumerate(graph_df.iterrows()):
        current_states = _booster_type_states(row["_active_boosters"])
        active_signature = tuple(
            (booster_type, state["signature"])
            for booster_type, state in sorted(current_states.items())
        )
        active_tooltip = "<br>".join(
            state["tooltip"] for state in current_states.values()
        )
        start = match_starts[row_index]
        end = row["_end_time"].to_pydatetime()
        previous_gap = (
            start - match_starts[row_index - 1]
            if row_index > 0
            else (
                match_starts[1] - start
                if len(match_starts) > 1
                else _MIN_BOOSTER_BAND_HALF_WIDTH * 2
            )
        )
        next_gap = (
            match_starts[row_index + 1] - start
            if row_index + 1 < len(match_starts)
            else previous_gap
        )
        previous_half_width = min(
            max(previous_gap / 2, _MIN_BOOSTER_BAND_HALF_WIDTH),
            _MAX_BOOSTER_BAND_HALF_WIDTH,
        )
        next_half_width = min(
            max(next_gap / 2, _MIN_BOOSTER_BAND_HALF_WIDTH),
            _MAX_BOOSTER_BAND_HALF_WIDTH,
        )
        start = start - previous_half_width
        end = max(end, match_starts[row_index] + next_half_width)

        for booster_type in list(open_regions):
            current_state = current_states.get(booster_type)
            open_region = open_regions[booster_type]
            if (
                current_state is None
                or (
                    current_state["signature"],
                    active_signature,
                )
                != open_region["signature"]
            ):
                completed_regions.append(open_regions.pop(booster_type))

        for booster_type, current_state in current_states.items():
            region_signature = (
                current_state["signature"],
                active_signature,
            )
            if booster_type in open_regions:
                open_regions[booster_type]["end"] = end
            else:
                open_regions[booster_type] = {
                    **current_state,
                    "signature": region_signature,
                    "tooltip": active_tooltip,
                    "type": booster_type,
                    "start": start,
                    "end": end,
                }

    completed_regions.extend(open_regions.values())
    return completed_regions


def _rgba_for_booster(booster_type: str, effective_percent: float) -> str:
    red, green, blue = _BOOSTER_COLORS[booster_type]
    opacity = min(0.82, 0.25 + effective_percent / 1000)
    return f"rgba({red},{green},{blue},{opacity:.3f})"


def _get_axis_range(values: pd.Series) -> list[float]:
    numeric_values = pd.to_numeric(values, errors="coerce").dropna()
    if numeric_values.empty:
        return [0, 1]

    low = float(numeric_values.min())
    high = float(numeric_values.max())
    padding = max((high - low) * 0.08, abs(high) * 0.05, 1.0)
    return [low - padding, high + padding]


def _prepare_booster_performance_data(
    player_performance_df: pd.DataFrame,
    booster_service: BoosterService,
    match_history_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame | None:
    if player_performance_df.empty:
        print("No player performance data available for plotting")
        return None

    required_columns = (
        "start_time",
        "status",
        "player.score",
        "player.kills",
        "player.deaths",
    )
    missing_columns = [
        column
        for column in required_columns
        if column not in player_performance_df.columns
    ]
    if missing_columns:
        raise ValueError(
            f"Player performance data is missing required columns: {missing_columns}"
        )

    graph_df = player_performance_df.copy()
    graph_df["_start_time"] = pd.to_datetime(
        graph_df["start_time"], errors="coerce", utc=True
    )
    if "end_time" in graph_df.columns:
        graph_df["_end_time"] = pd.to_datetime(
            graph_df["end_time"], errors="coerce", utc=True
        ).fillna(graph_df["_start_time"])
    else:
        graph_df["_end_time"] = graph_df["_start_time"]

    graph_df = graph_df[graph_df["_start_time"].notna()].sort_values(
        "_start_time", kind="stable"
    )
    if graph_df.empty:
        print("No valid replay timestamps available for plotting")
        return None

    first_activation = booster_service.first_activation_timestamp
    if first_activation is not None:
        activation_time = pd.Timestamp(first_activation)
        prior_matches = graph_df.loc[
            graph_df["_start_time"] < activation_time, "_start_time"
        ]
        first_visible_match = (
            prior_matches.iloc[-1] if not prior_matches.empty else activation_time
        )
        graph_df = graph_df[graph_df["_start_time"] >= first_visible_match]
        if graph_df.empty:
            print("No player matches available in the booster analysis window")
            return None

    history_df = player_performance_df if match_history_df is None else match_history_df
    if "start_time" not in history_df.columns:
        raise ValueError("Match history data is missing required column: start_time")
    match_start_times = pd.to_datetime(
        history_df["start_time"], errors="coerce", utc=True
    ).dropna()
    match_start_times = [timestamp.to_pydatetime() for timestamp in match_start_times]
    graph_df["_active_boosters"] = [
        booster_service.get_active_boosters(
            start_time.to_pydatetime(),
            end_time.to_pydatetime(),
            match_start_times=match_start_times,
        )
        for start_time, end_time in zip(graph_df["_start_time"], graph_df["_end_time"])
    ]

    graph_df["score"] = pd.to_numeric(graph_df["player.score"], errors="coerce")
    graph_df["_kills"] = graph_df["player.kills"].map(_count_kills)
    graph_df["_deaths"] = graph_df["player.deaths"].map(_count_deaths)
    graph_df["kd_ratio"] = graph_df["_kills"].astype(float)
    has_deaths = graph_df["_deaths"] > 0
    graph_df.loc[has_deaths, "kd_ratio"] = (
        graph_df.loc[has_deaths, "_kills"] / graph_df.loc[has_deaths, "_deaths"]
    )
    graph_df["rolling_win_rate"] = (
        graph_df["status"]
        .eq("success")
        .astype(float)
        .rolling(_ROLLING_WIN_WINDOW, min_periods=1)
        .mean()
        .mul(100)
    )
    return graph_df


def _normalize_br_delta_rows(graph_df: pd.DataFrame) -> pd.DataFrame:
    if "player.battle_rating_delta" not in graph_df.columns:
        raise ValueError(
            "Player performance data is missing required column: "
            "player.battle_rating_delta"
        )
    normalized_df = graph_df.copy()
    normalized_df["_raw_br_delta"] = pd.to_numeric(
        normalized_df["player.battle_rating_delta"], errors="coerce"
    )
    normalized_df = normalized_df.loc[
        normalized_df["_raw_br_delta"].notna()
        & normalized_df["_raw_br_delta"].le(0)
    ].copy()
    normalized_df["battle_rating_delta"] = (
        normalized_df["_raw_br_delta"] + 0.5
    ).clip(-0.5, 0.5)
    return normalized_df


def _default_br_delta_player_name(graph_df: pd.DataFrame) -> str:
    if config.player_name:
        return config.player_name

    if "player.username" in graph_df.columns:
        player_names = (
            graph_df["player.username"]
            .dropna()
            .astype(str)
            .str.strip()
            .loc[lambda values: values.ne("")]
            .unique()
        )
        if len(player_names) == 1:
            return player_names[0]

    return "Replay Author"


def _create_booster_performance_figure(
    player_performance_df: pd.DataFrame,
    metric_key: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    player_name: Optional[str] = None,
    match_history_df: Optional[pd.DataFrame] = None,
    country_filters: Optional[list[Country]] = None,
    *,
    booster_service: BoosterService,
) -> go.Figure | None:
    """Create one metric figure with hoverable active-booster intervals."""
    graph_df = _prepare_booster_performance_data(
        player_performance_df,
        booster_service,
        match_history_df,
    )
    if graph_df is None:
        return None

    if metric_key not in {metric[0] for metric in _METRICS}:
        raise ValueError(f"Unsupported booster graph metric: {metric_key}")

    if metric_key == "battle_rating_delta":
        graph_df = _normalize_br_delta_rows(graph_df)
        if graph_df.empty:
            print("No valid battle-rating delta data available for plotting")
            return None
        if not player_name:
            player_name = _default_br_delta_player_name(graph_df)

    boosted_battle_percentage = (
        sum(bool(active_boosters) for active_boosters in graph_df["_active_boosters"])
        / len(graph_df)
        * 100
    )

    regions = _get_booster_regions(graph_df)
    hover_customdata = [
        [
            status,
            kills,
            deaths,
            _active_booster_tooltip(active),
            *(
                [raw_delta]
                if metric_key == "battle_rating_delta"
                else []
            ),
        ]
        for status, kills, deaths, active, raw_delta in zip(
            graph_df["status"],
            graph_df["_kills"],
            graph_df["_deaths"],
            graph_df["_active_boosters"],
            graph_df.get("_raw_br_delta", pd.Series([None] * len(graph_df), index=graph_df.index)),
        )
    ]
    booster_note = (
        "Shaded bands identify booster-active matches; shade strength reflects "
        "effective bonus after stacking."
        if regions
        else "No recorded booster activations overlap the displayed matches."
    )
    countries = config.country_filters if country_filters is None else country_filters
    figure_result = None
    for metric in _METRICS:
        if metric[0] != metric_key:
            continue
        column, name = metric[:2]
        axis_title, base_title = metric[-2:]
        if column == "rolling_win_rate":
            axis_range = [0, 100]
        elif column == "kd_ratio":
            axis_range = [0, _get_axis_range(graph_df[column])[1]]
        elif column == "battle_rating_delta":
            axis_range = [-0.55, 0.55]
        else:
            axis_range = _get_axis_range(graph_df[column])
        if column != "battle_rating_delta":
            axis_range[0] = -axis_range[1] * 0.05

        figure = go.Figure()
        if column == "battle_rating_delta":
            figure.add_hline(y=0, line_color="lightgray", line_width=1)
        for region in regions:
            low, high = axis_range
            x_values = [
                region["start"],
                region["end"],
                region["end"],
                region["start"],
                region["start"],
            ]
            region_color = _rgba_for_booster(
                region["type"], region["effective_percent"]
            )
            figure.add_shape(
                type="rect",
                x0=region["start"],
                x1=region["end"],
                y0=low,
                y1=high,
                fillcolor=region_color,
                line=dict(width=0),
                layer="below",
            )
            figure.add_trace(
                go.Scatter(
                    x=x_values,
                    y=[low, low, high, high, low],
                    mode="lines",
                    line=dict(width=0),
                    fill="toself",
                    fillcolor="rgba(0,0,0,0.01)",
                    hoveron="fills",
                    text=[region["tooltip"]] * len(x_values),
                    hoverinfo="text",
                    hoverlabel=dict(align="left"),
                    showlegend=False,
                    name=f"{_BOOSTER_DISPLAY[region['type']]} booster",
                )
            )

        for booster_type in ("silver_lions", "research"):
            red, green, blue = _BOOSTER_COLORS[booster_type]
            figure.add_trace(
                go.Scatter(
                    x=[None],
                    y=[None],
                    mode="markers",
                    marker=dict(
                        symbol="square",
                        size=12,
                        color=f"rgb({red},{green},{blue})",
                    ),
                    name=f"{_BOOSTER_DISPLAY[booster_type]} booster",
                    hoverinfo="skip",
                    legendgroup=booster_type,
                )
            )

        number_format = (
            ".1f"
            if column == "rolling_win_rate"
            else ".3f"
            if column == "battle_rating_delta"
            else ".2f"
        )
        suffix = "%" if column == "rolling_win_rate" else ""
        raw_delta_hover = (
            "Raw BR delta: %{customdata[4]:.3f}<br>"
            if column == "battle_rating_delta"
            else ""
        )
        figure.add_trace(
            go.Scatter(
                x=graph_df["_start_time"],
                y=graph_df[column],
                mode="lines",
                line=dict(color=PLOTLY_SINGLE_COLOR, width=2),
                name=name,
                customdata=hover_customdata,
                hovertemplate=(
                    "%{x|%Y-%m-%d %H:%M}<br>"
                    + f"{name}: %{{y:{number_format}}}{suffix}<br>"
                    + raw_delta_hover
                    + "Result: %{customdata[0]}<br>"
                    + "Kills / deaths: %{customdata[1]} / %{customdata[2]}<br>"
                    + "Active boosters: %{customdata[3]}<extra></extra>"
                ),
            )
        )
        figure.update_xaxes(
            title_text="Replay time",
            automargin=True,
            showticklabels=True,
            gridcolor="lightgray",
        )

        figure.update_yaxes(
            title_text=axis_title,
            range=axis_range,
            automargin=True,
            gridcolor="lightgray",
        )

        title_filters: OrderedDict[str, Optional[str]] = OrderedDict()
        if player_name:
            title_filters["Player"] = player_name
        title_filters["Battles"] = str(len(graph_df))
        if countries:
            country_label = "Country" if len(countries) == 1 else "Countries"
            title_filters[country_label] = ", ".join(
                country.value for country in countries
            )
        title_filters["Boosted Battles"] = f"{boosted_battle_percentage:.1f}%"
        if column == "rolling_win_rate":
            title_filters["Win Rate Window"] = f"{_ROLLING_WIN_WINDOW} matches"
        title = title_builder.build_title(base_title, filters=title_filters)

        metric_note = booster_note
        if column == "kd_ratio":
            metric_note = (
                "K/D is per match; with zero deaths, K/D equals kills. " + booster_note
            )
        elif column == "rolling_win_rate":
            metric_note = (
                f"Win rate is the trailing {_ROLLING_WIN_WINDOW}-match percentage. "
                + booster_note
            )
        elif column == "battle_rating_delta":
            metric_note = (
                "BR delta is shifted by 0.5: 0 is balanced, negative is an uptier, "
                "and positive is a downtier. "
                + booster_note
            )

        figure.add_annotation(
            x=0.5,
            y=-0.35,
            xref="paper",
            yref="paper",
            text=metric_note,
            showarrow=False,
            font=dict(size=10),
            xanchor="center",
            yanchor="top",
            align="center",
        )
        figure.update_layout(
            title_text="",
            width=get_graph_width(),
            height=500,
            plot_bgcolor="white",
            hovermode="closest",
            legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.02),
            margin=dict(l=100, r=150, t=80, b=140, pad=10),
        )
        _add_booster_figure_title(figure, title)
        figure_result = figure

    return figure_result


def _add_booster_strength_columns(graph_df: pd.DataFrame) -> pd.DataFrame:
    booster_states = [
        _booster_type_states(active_boosters)
        for active_boosters in graph_df["_active_boosters"]
    ]
    for booster_type in _BOOSTER_COLORS:
        graph_df[f"_{booster_type}_effective_percent"] = [
            states.get(booster_type, {}).get("effective_percent", 0.0)
            for states in booster_states
        ]
    return graph_df


def _booster_strength_level(effective_percent: float) -> str:
    return f"{float(effective_percent):g}%"


def _booster_component_counts(
    active_boosters: list,
    booster_type: str,
) -> dict[str, int]:
    counts = defaultdict(int)
    for booster in active_boosters:
        if booster.type.value == booster_type:
            counts[_booster_strength_level(booster.amount_percent)] += 1
    return dict(counts) if counts else {"0%": 0}


def _prepare_booster_outcomes(
    player_performance_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    match_history_df: Optional[pd.DataFrame] = None,
    *,
    booster_service: BoosterService,
) -> pd.DataFrame | None:
    graph_df = _prepare_booster_performance_data(
        player_performance_df,
        booster_service,
        match_history_df,
    )
    if graph_df is None:
        return None

    if metric == "battle_rating_delta":
        graph_df = _normalize_br_delta_rows(graph_df)
        if graph_df.empty:
            print("No valid battle-rating delta data available for booster analysis")
            return None

    graph_df = _add_booster_strength_columns(graph_df)

    if metric == "score":
        graph_df["_outcome"] = graph_df["score"]
    elif metric == "kd_ratio":
        graph_df["_outcome"] = graph_df["kd_ratio"]
    elif metric == "rolling_win_rate":
        graph_df["_outcome"] = graph_df["status"].eq("success").astype(float)
    elif metric == "battle_rating_delta":
        graph_df["_outcome"] = graph_df["battle_rating_delta"]
    else:
        raise ValueError(f"Unsupported booster analysis metric: {metric}")

    return graph_df


def _summarize_outcome_group(
    outcomes: np.ndarray,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    rng: np.random.Generator,
) -> tuple[float, float, float]:
    if metric == "rolling_win_rate":
        count = len(outcomes)
        proportion = float(outcomes.mean())
        z = 1.959963984540054
        denominator = 1 + z**2 / count
        center = (proportion + z**2 / (2 * count)) / denominator
        half_width = (
            z
            * np.sqrt(proportion * (1 - proportion) / count + z**2 / (4 * count**2))
            / denominator
        )
        return (
            proportion * 100,
            max(0.0, center - half_width) * 100,
            min(1.0, center + half_width) * 100,
        )

    estimate = float(np.median(outcomes))
    if len(outcomes) == 1:
        return estimate, float("nan"), float("nan")
    bootstrapped_medians = np.fromiter(
        (
            np.median(rng.choice(outcomes, size=len(outcomes), replace=True))
            for _ in range(1000)
        ),
        dtype=float,
        count=1000,
    )
    lower, upper = np.percentile(bootstrapped_medians, [2.5, 97.5])
    return estimate, float(lower), float(upper)


def _mean_in_display_units(
    outcomes: np.ndarray,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
) -> float:
    scale = 100.0 if metric == "rolling_win_rate" else 1.0
    return float(np.mean(outcomes) * scale)


def _format_analysis_number(value: float) -> str:
    formatted = f"{value:.3g}"
    if "e" not in formatted.lower():
        return formatted
    return format(Decimal(formatted), "f")


def _summarize_dose_response(
    graph_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(20261129)
    summaries = {}
    for booster_type, booster_name in _BOOSTER_DISPLAY.items():
        strength_column = f"_{booster_type}_effective_percent"
        groups = []
        for amount, group in graph_df.groupby(strength_column, sort=True):
            outcomes = group["_outcome"].dropna().to_numpy(dtype=float)
            if not len(outcomes):
                continue
            estimate, lower, upper = _summarize_outcome_group(
                outcomes,
                metric,
                rng,
            )
            groups.append(
                {
                    "Booster": booster_name,
                    "booster_type": booster_type,
                    "Effective %": float(amount),
                    "Matches": len(outcomes),
                    "outcomes": outcomes,
                    "Observed outcome": estimate,
                    "Observed CI lower": lower,
                    "Observed CI upper": upper,
                }
            )
        summaries[booster_type] = pd.DataFrame(groups)
    return summaries


def _summarize_activation_cohorts(
    graph_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
) -> pd.DataFrame:
    research_active = graph_df["_research_effective_percent"].gt(0)
    silver_lions_active = graph_df["_silver_lions_effective_percent"].gt(0)
    cohort_masks = (
        ("No boosters", ~research_active & ~silver_lions_active),
        ("Research only", research_active & ~silver_lions_active),
        ("Silver Lions only", silver_lions_active & ~research_active),
        ("Both boosters", research_active & silver_lions_active),
    )
    baseline = (
        graph_df.loc[cohort_masks[0][1], "_outcome"].dropna().to_numpy(dtype=float)
    )
    rng = np.random.default_rng(20261129)
    rows = []
    for cohort, mask in cohort_masks:
        outcomes = graph_df.loc[mask, "_outcome"].dropna().to_numpy(dtype=float)
        if len(outcomes) < _MINIMUM_BOOSTER_LEVEL_MATCHES:
            continue
        observed, lower, upper = _summarize_outcome_group(outcomes, metric, rng)
        if cohort == "No boosters":
            difference = 0.0
            difference_ci = "Reference"
        elif len(baseline) < _MINIMUM_BOOSTER_LEVEL_MATCHES:
            difference = float("nan")
            difference_ci = (
                "Not estimable: fewer than "
                f"{_MINIMUM_BOOSTER_LEVEL_MATCHES} no-booster matches"
            )
        else:
            statistic = np.mean if metric == "rolling_win_rate" else np.median
            scale = 100.0 if metric == "rolling_win_rate" else 1.0
            difference = float((statistic(outcomes) - statistic(baseline)) * scale)
            bootstrapped_differences = np.fromiter(
                (
                    (
                        statistic(
                            rng.choice(outcomes, size=len(outcomes), replace=True)
                        )
                        - statistic(
                            rng.choice(baseline, size=len(baseline), replace=True)
                        )
                    )
                    * scale
                    for _ in range(1000)
                ),
                dtype=float,
                count=1000,
            )
            lower_difference, upper_difference = np.percentile(
                bootstrapped_differences,
                [2.5, 97.5],
            )
            difference_ci = (
                f"{_format_analysis_number(lower_difference)} to "
                f"{_format_analysis_number(upper_difference)}"
            )
        rows.append(
            {
                "Cohort": cohort,
                "Matches": len(outcomes),
                "Observed outcome": observed,
                "Observed CI lower": lower,
                "Observed CI upper": upper,
                "outcomes": outcomes,
                "Difference vs no boosters": difference,
                "95% CI for difference": difference_ci,
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "Cohort",
            "Matches",
            "Observed outcome",
            "Observed CI lower",
            "Observed CI upper",
            "outcomes",
            "Difference vs no boosters",
            "95% CI for difference",
        ],
    )


def _build_booster_figure_title(
    base_title: str,
    graph_df: pd.DataFrame,
    player_name: Optional[str],
    country_filters: Optional[list[Country]],
) -> str:
    countries = config.country_filters if country_filters is None else country_filters
    title_filters: OrderedDict[str, Optional[str]] = OrderedDict()
    if player_name:
        title_filters["Player"] = player_name
    title_filters["Battles"] = str(len(graph_df))
    if countries:
        country_label = "Country" if len(countries) == 1 else "Countries"
        title_filters[country_label] = ", ".join(country.value for country in countries)
    title_filters["Boosted Battles"] = (
        f"{graph_df['_active_boosters'].map(bool).mean() * 100:.1f}%"
    )
    title_filters["Min Appearances"] = str(_MINIMUM_BOOSTER_LEVEL_MATCHES)
    return title_builder.build_title(base_title, filters=title_filters)


def _add_booster_figure_title(
    figure: go.Figure,
    title: str,
    *,
    top_clearance: Optional[int] = None,
) -> None:
    add_visible_plot_title(figure, title, top_clearance=top_clearance)


def _create_booster_dose_response_figure(
    player_performance_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    player_name: Optional[str] = None,
    match_history_df: Optional[pd.DataFrame] = None,
    country_filters: Optional[list[Country]] = None,
    *,
    booster_service: BoosterService,
) -> go.Figure | None:
    """Plot per-match outcomes by effective strength, with counts and intervals."""
    graph_df = _prepare_booster_outcomes(
        player_performance_df,
        metric,
        match_history_df,
        booster_service=booster_service,
    )
    if graph_df is None:
        return None

    graph_df = graph_df.dropna(subset=["_outcome"])
    if graph_df.empty:
        print("No valid match outcomes available for booster dose-response plotting")
        return None

    if metric == "battle_rating_delta" and not player_name:
        player_name = _default_br_delta_player_name(graph_df)

    summaries = _summarize_dose_response(graph_df, metric)
    for booster_type, summary in summaries.items():
        if not summary.empty:
            summaries[booster_type] = summary[
                summary["Matches"] >= _MINIMUM_BOOSTER_LEVEL_MATCHES
            ]
    available_booster_types = [
        booster_type
        for booster_type in _BOOSTER_DISPLAY
        if not summaries[booster_type].empty
    ]
    if not available_booster_types:
        print(
            "No booster strength levels have at least "
            f"{_MINIMUM_BOOSTER_LEVEL_MATCHES} matches for dose-response plotting"
        )
        return None

    is_win_rate = metric == "rolling_win_rate"
    metric_name = {
        "score": "Score",
        "kd_ratio": "K/D",
        "rolling_win_rate": "Win rate",
        "battle_rating_delta": "BR delta (normalized)",
    }[metric]
    has_multiple_rows = len(available_booster_types) > 1
    has_rotated_labels = (
        max(len(summaries[booster_type]) for booster_type in available_booster_types)
        > 7
    )
    vertical_spacing = (
        0.30
        if has_rotated_labels and has_multiple_rows
        else 0.14 if has_multiple_rows else 0
    )
    figure_height = (
        900
        if has_multiple_rows and has_rotated_labels
        else 680 if has_multiple_rows else 650 if has_rotated_labels else 500
    )
    bottom_margin = (
        220
        if has_multiple_rows and has_rotated_labels
        else 150 if has_rotated_labels else 100
    )
    note_y = -0.30 if has_rotated_labels else -0.12
    figure = make_subplots(
        rows=len(available_booster_types),
        cols=1,
        shared_yaxes=True,
        subplot_titles=[
            _BOOSTER_DISPLAY[booster_type] for booster_type in available_booster_types
        ],
        vertical_spacing=vertical_spacing,
    )

    for row, booster_type in enumerate(available_booster_types, start=1):
        summary = summaries[booster_type]
        zero_strength = summary.loc[summary["Effective %"].eq(0)]
        if not zero_strength.empty:
            figure.add_hline(
                y=_mean_in_display_units(zero_strength.iloc[0]["outcomes"], metric),
                line_dash="dot",
                line_color=PLOTLY_CONCLUSION_COLORS["neutral"],
                line_width=1.5,
                layer="below",
                row=row,
                col=1,
                exclude_empty_subplots=False,
            )
        labels = [
            f"{amount:g}% (n={count})"
            for amount, count in zip(summary["Effective %"], summary["Matches"])
        ]
        if is_win_rate:
            figure.add_trace(
                go.Scatter(
                    x=labels,
                    y=summary["Observed outcome"],
                    mode="markers",
                    marker=dict(size=10, color=PLOTLY_SINGLE_COLOR),
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=(
                            summary["Observed CI upper"] - summary["Observed outcome"]
                        ),
                        arrayminus=(
                            summary["Observed outcome"] - summary["Observed CI lower"]
                        ),
                        thickness=1.5,
                        width=4,
                    ),
                    customdata=summary[
                        ["Matches", "Observed CI lower", "Observed CI upper"]
                    ],
                    hovertemplate=(
                        "Effective strength: %{x}<br>"
                        "Win rate: %{y:.1f}%<br>"
                        "95% Wilson CI: %{customdata[1]:.1f}%–%{customdata[2]:.1f}%"
                        "<extra></extra>"
                    ),
                    showlegend=False,
                    name=_BOOSTER_DISPLAY[booster_type],
                ),
                row=row,
                col=1,
            )
        else:
            for label, outcomes in zip(labels, summary["outcomes"]):
                figure.add_trace(
                    go.Box(
                        x=[label] * len(outcomes),
                        y=outcomes,
                        name=label,
                        boxpoints="all",
                        jitter=0.32,
                        pointpos=0,
                        marker=dict(size=5, color=PLOTLY_SINGLE_COLOR),
                        line=dict(color=PLOTLY_SINGLE_COLOR),
                        fillcolor="rgba(80, 120, 180, 0.18)",
                        hovertemplate=(
                            "Effective strength: %{x}<br>"
                            f"{metric_name}: %{{y:.3g}}<extra></extra>"
                        ),
                        showlegend=False,
                    ),
                    row=row,
                    col=1,
                )
            has_interval = summary["Observed CI lower"].notna()
            interval_summary = summary[has_interval]
            figure.add_trace(
                go.Scatter(
                    x=[
                        f"{amount:g}% (n={count})"
                        for amount, count in zip(
                            interval_summary["Effective %"],
                            interval_summary["Matches"],
                        )
                    ],
                    y=interval_summary["Observed outcome"],
                    mode="markers",
                    marker=dict(
                        size=10,
                        color="white",
                        line=dict(color=PLOTLY_SINGLE_COLOR, width=2),
                    ),
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=(
                            interval_summary["Observed CI upper"]
                            - interval_summary["Observed outcome"]
                        ),
                        arrayminus=(
                            interval_summary["Observed outcome"]
                            - interval_summary["Observed CI lower"]
                        ),
                        thickness=1.5,
                        width=4,
                    ),
                    hovertemplate=(
                        "Effective strength: %{x}<br>"
                        f"Median {metric_name}: %{{y:.3g}}"
                        "<br>95% bootstrap CI for median"
                        "<extra></extra>"
                    ),
                    showlegend=False,
                    name=f"Median {metric_name}",
                ),
                row=row,
                col=1,
            )
        figure.update_xaxes(
            title_text=(
                "Effective booster strength (match count shown)"
                if row == len(available_booster_types)
                else ""
            ),
            categoryorder="array",
            categoryarray=labels,
            tickangle=45 if len(labels) > 7 else 0,
            automargin=True,
            gridcolor="lightgray",
            gridwidth=1,
            zeroline=False,
            row=row,
            col=1,
        )
        figure.update_yaxes(
            title_text="Win rate (%)" if is_win_rate else metric_name,
            automargin=True,
            ticksuffix="%" if is_win_rate else "",
            gridcolor="lightgray",
            gridwidth=1,
            zeroline=False,
            row=row,
            col=1,
        )

    note = (
        "Each dot shows a match; white markers show medians with 95% bootstrap "
        "intervals (descriptive, unadjusted). Dotted lines show the 0% "
        "effective-strength mean for each booster when n >= 5."
        if not is_win_rate
        else "Points show observed win rates with 95% Wilson intervals "
        "(descriptive, unadjusted). Dotted lines show the 0% "
        "effective-strength mean for each booster when n >= 5."
    )
    title = _build_booster_figure_title(
        f"{metric_name} by Effective Booster Strength",
        graph_df,
        player_name,
        country_filters,
    )
    figure.update_layout(
        title_text="",
        width=get_graph_width(),
        height=figure_height,
        plot_bgcolor="white",
        hovermode="closest",
        margin=dict(l=100, r=40, t=80, b=bottom_margin, pad=10),
        showlegend=False,
    )
    if is_win_rate:
        figure.update_yaxes(
            range=[-5, 105],
            tickmode="array",
            tickvals=[0, 20, 40, 60, 80, 100],
        )
    figure.add_annotation(
        x=0.5,
        y=note_y,
        xref="paper",
        yref="paper",
        text=note,
        showarrow=False,
        font=dict(size=10),
        xanchor="center",
        yanchor="top",
        align="center",
    )
    _add_booster_figure_title(figure, title)
    return figure


def analyze_booster_activation_cohorts(
    player_performance_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    match_history_df: Optional[pd.DataFrame] = None,
    *,
    booster_service: BoosterService,
) -> pd.DataFrame | None:
    """Compare sufficiently sampled booster-activation cohorts descriptively."""
    graph_df = _prepare_booster_outcomes(
        player_performance_df,
        metric,
        match_history_df,
        booster_service=booster_service,
    )
    if graph_df is None:
        return None
    graph_df = graph_df.dropna(subset=["_outcome"])
    if graph_df.empty:
        print("No valid match outcomes available for booster cohort analysis")
        return None

    summary = _summarize_activation_cohorts(graph_df, metric)
    if metric == "rolling_win_rate":
        outcome_column = "Win rate (%)"
        difference_column = "Win-rate difference vs no boosters (pp)"
        difference_ci_column = "95% CI for difference (pp)"
    elif metric == "battle_rating_delta":
        outcome_column = "Median BR delta (normalized)"
        difference_column = "Median BR-delta difference vs no boosters"
        difference_ci_column = "95% CI for BR-delta difference"
    else:
        outcome_column = "Median outcome"
        difference_column = "Median difference vs no boosters"
        difference_ci_column = "95% CI for difference"
    table = summary[
        [
            "Cohort",
            "Matches",
            "Observed outcome",
            "Difference vs no boosters",
            "95% CI for difference",
        ]
    ].rename(
        columns={
            "Observed outcome": outcome_column,
            "Difference vs no boosters": difference_column,
            "95% CI for difference": difference_ci_column,
        }
    )
    table[outcome_column] = table[outcome_column].round(3)
    table[difference_column] = table[difference_column].round(3)
    return table


def create_booster_activation_cohort_figure(
    player_performance_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    player_name: Optional[str] = None,
    match_history_df: Optional[pd.DataFrame] = None,
    country_filters: Optional[list[Country]] = None,
    *,
    booster_service: BoosterService,
) -> go.Figure | None:
    """Plot observed outcomes for mutually exclusive booster cohorts."""
    graph_df = _prepare_booster_outcomes(
        player_performance_df,
        metric,
        match_history_df,
        booster_service=booster_service,
    )
    if graph_df is None:
        return None
    graph_df = graph_df.dropna(subset=["_outcome"])
    if graph_df.empty:
        print("No valid match outcomes available for booster cohort plotting")
        return None

    summary = _summarize_activation_cohorts(graph_df, metric)
    if summary.empty:
        print(
            "No booster activation cohorts have at least "
            f"{_MINIMUM_BOOSTER_LEVEL_MATCHES} matches for plotting"
        )
        return None

    is_win_rate = metric == "rolling_win_rate"
    is_br_delta = metric == "battle_rating_delta"
    metric_name = {
        "score": "Score",
        "kd_ratio": "K/D",
        "rolling_win_rate": "Win rate",
        "battle_rating_delta": "BR delta (normalized)",
    }[metric]
    if is_br_delta and not player_name:
        player_name = _default_br_delta_player_name(graph_df)
    labels = [
        f"{cohort} (n={matches})"
        for cohort, matches in zip(summary["Cohort"], summary["Matches"])
    ]
    figure = go.Figure()
    if is_br_delta:
        figure.add_hline(
            y=0,
            line_color="lightgray",
            line_width=1,
            layer="below",
        )
    no_booster_summary = summary.loc[summary["Cohort"].eq("No boosters")]
    if not no_booster_summary.empty:
        figure.add_hline(
            y=_mean_in_display_units(no_booster_summary.iloc[0]["outcomes"], metric),
            line_dash="dot",
            line_color=PLOTLY_CONCLUSION_COLORS["neutral"],
            line_width=1.5,
            layer="below",
        )
    if is_win_rate:
        figure.add_trace(
            go.Scatter(
                x=labels,
                y=summary["Observed outcome"],
                mode="markers",
                marker=dict(size=10, color=PLOTLY_SINGLE_COLOR),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=summary["Observed CI upper"] - summary["Observed outcome"],
                    arrayminus=summary["Observed outcome"]
                    - summary["Observed CI lower"],
                    thickness=1.5,
                    width=4,
                ),
                customdata=summary[
                    ["Matches", "Observed CI lower", "Observed CI upper"]
                ],
                hovertemplate=(
                    "%{x}<br>"
                    "Win rate: %{y:.1f}%<br>"
                    "95% Wilson CI: %{customdata[1]:.1f}%–%{customdata[2]:.1f}%"
                    "<extra></extra>"
                ),
                showlegend=False,
                name="Observed win rate",
            )
        )
    else:
        for label, outcomes in zip(labels, summary["outcomes"]):
            figure.add_trace(
                go.Box(
                    x=[label] * len(outcomes),
                    y=outcomes,
                    name=label,
                    boxpoints="all",
                    jitter=0.32,
                    pointpos=0,
                    marker=dict(size=5, color=PLOTLY_SINGLE_COLOR),
                    line=dict(color=PLOTLY_SINGLE_COLOR),
                    fillcolor="rgba(80, 120, 180, 0.18)",
                    hovertemplate=(
                        "%{x}<br>" f"{metric_name}: %{{y:.3g}}<extra></extra>"
                    ),
                    showlegend=False,
                )
            )
        figure.add_trace(
            go.Scatter(
                x=labels,
                y=summary["Observed outcome"],
                mode="markers",
                marker=dict(
                    size=10,
                    color="white",
                    line=dict(color=PLOTLY_SINGLE_COLOR, width=2),
                ),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=summary["Observed CI upper"] - summary["Observed outcome"],
                    arrayminus=summary["Observed outcome"]
                    - summary["Observed CI lower"],
                    thickness=1.5,
                    width=4,
                ),
                hovertemplate=(
                    "%{x}<br>"
                    f"Median {metric_name}: %{{y:.3g}}<br>"
                    "95% bootstrap CI for median<extra></extra>"
                ),
                showlegend=False,
                name=f"Median {metric_name}",
            )
        )

    countries = config.country_filters if country_filters is None else country_filters
    title = _build_booster_figure_title(
        f"{metric_name} by Booster Activation Cohort",
        graph_df,
        player_name,
        countries,
    )
    figure.update_xaxes(
        title_text="Booster activation cohort",
        categoryorder="array",
        categoryarray=labels,
        automargin=True,
        gridcolor="lightgray",
        gridwidth=1,
        zeroline=False,
    )
    figure.update_yaxes(
        title_text="Win rate (%)" if is_win_rate else metric_name,
        automargin=True,
        ticksuffix="%" if is_win_rate else "",
        gridcolor="lightgray",
        gridwidth=1,
        zeroline=False,
    )
    if is_win_rate:
        figure.update_yaxes(
            range=[-5, 105],
            tickmode="array",
            tickvals=[0, 20, 40, 60, 80, 100],
        )
    figure.update_layout(
        title_text="",
        width=get_graph_width(),
        height=520,
        plot_bgcolor="white",
        hovermode="closest",
        margin=dict(l=100, r=40, t=80, b=120, pad=10),
        showlegend=False,
    )
    figure.add_annotation(
        x=0.5,
        y=-0.24,
        xref="paper",
        yref="paper",
        text=(
            "BR delta is matchmaker position (more positive = more downtier); "
            "cohorts are mutually exclusive and unadjusted. Dotted line shows "
            "the no-booster mean when n >= 5."
            if is_br_delta
            else (
                "Higher values are better; cohorts are mutually exclusive and "
                "unadjusted. Dotted line shows the no-booster mean when n >= 5."
            )
        ),
        showarrow=False,
        font=dict(size=10),
        xanchor="center",
        yanchor="top",
        align="center",
    )
    _add_booster_figure_title(figure, title, top_clearance=60)
    return figure


def _fit_adjusted_booster_model(
    graph_df: pd.DataFrame,
) -> tuple[
    dict[tuple[str, str], tuple[float, float, float]],
    dict[str, int],
    dict[str, str],
    set[tuple[str, str]],
]:
    """Fit exact-strength estimates on all complete matches with HC3 intervals."""
    model_df = graph_df.copy()
    numeric_controls = []
    for column in ("player.battle_rating", "player.battle_rating_delta"):
        if (
            column == "player.battle_rating_delta"
            and graph_df.attrs.get("booster_metric") == "battle_rating_delta"
        ):
            continue
        if column in model_df.columns:
            model_df[column] = pd.to_numeric(model_df[column], errors="coerce")
            if model_df[column].nunique(dropna=True) > 1:
                numeric_controls.append(column)

    if "_start_time" in model_df.columns:
        timestamps = pd.to_datetime(model_df["_start_time"], errors="coerce", utc=True)
        model_df["_days_since_start"] = (
            timestamps - timestamps.min()
        ).dt.total_seconds() / (24 * 60 * 60)
        if model_df["_days_since_start"].nunique(dropna=True) > 1:
            numeric_controls.append("_days_since_start")

    component_columns = {
        booster_type: f"_{booster_type}_component_counts"
        for booster_type in _BOOSTER_COLORS
    }
    for booster_type, column in component_columns.items():
        model_df[column] = [
            _booster_component_counts(active_boosters, booster_type)
            for active_boosters in model_df["_active_boosters"]
        ]
    model_df = model_df.dropna(subset=["_outcome", *numeric_controls])
    model_n = len(model_df)
    if not model_n:
        return (
            {},
            {booster_type: 0 for booster_type in _BOOSTER_COLORS},
            {
                booster_type: "No complete matches available for the adjusted model"
                for booster_type in _BOOSTER_COLORS
            },
            set(),
        )

    estimates = {}
    model_counts = {}
    model_notes = {}
    unestimable_doses = set()
    estimate_scale = (
        100.0 if graph_df.attrs.get("booster_metric") == "rolling_win_rate" else 1.0
    )
    for booster_type in _BOOSTER_COLORS:
        level_column = component_columns[booster_type]
        levels = sorted(
            {
                level
                for component_counts in model_df[level_column]
                for level in component_counts
            },
            key=lambda level: float(level.rstrip("%")),
        )
        fit_df = model_df
        fit_n = len(fit_df)
        model_counts[booster_type] = fit_n
        if "0%" not in levels:
            model_notes[booster_type] = "No 0% unboosted reference matches"
            continue

        columns = [np.ones(fit_n)]
        dose_columns = {}
        for level in levels:
            if level == "0%":
                continue
            columns.append(
                fit_df[level_column]
                .map(lambda component_counts: component_counts.get(level, 0))
                .to_numpy(dtype=float)
            )
            dose_columns[(booster_type, level)] = len(columns) - 1

        other_booster = next(
            candidate for candidate in _BOOSTER_COLORS if candidate != booster_type
        )
        other_level_column = component_columns[other_booster]
        other_levels = sorted(
            {
                level
                for component_counts in fit_df[other_level_column]
                for level in component_counts
                if level != "0%"
            },
            key=lambda level: float(level.rstrip("%")),
        )
        for level in other_levels:
            columns.append(
                fit_df[other_level_column]
                .map(lambda component_counts: component_counts.get(level, 0))
                .to_numpy(dtype=float)
            )
        both_active = (
            fit_df[level_column].map(lambda counts: sum(counts.values()) > 0)
            & fit_df[other_level_column].map(lambda counts: sum(counts.values()) > 0)
        ).to_numpy(dtype=float)
        if np.any(both_active) and np.any(both_active == 0):
            columns.append(both_active)
        for control in numeric_controls:
            values = fit_df[control].to_numpy(dtype=float)
            standard_deviation = float(values.std())
            if standard_deviation > 0:
                columns.append((values - values.mean()) / standard_deviation)

        design = np.column_stack(columns)
        rank = np.linalg.matrix_rank(design)
        if fit_n <= rank + 5:
            model_notes[booster_type] = (
                "Insufficient matches for the number of booster component levels "
                "and controls"
            )
            continue

        outcome = fit_df["_outcome"].to_numpy(dtype=float)
        design_inverse = np.linalg.pinv(
            design,
            rcond=max(design.shape) * np.finfo(float).eps,
        )
        coefficients = design_inverse @ outcome
        residuals = outcome - design @ coefficients
        leverage = np.einsum("ij,ji->i", design, design_inverse)
        adjusted_residuals = residuals / np.maximum(1 - leverage, 1e-10)
        weighted_inverse = design_inverse * adjusted_residuals[np.newaxis, :]
        covariance = weighted_inverse @ weighted_inverse.T
        standard_errors = np.sqrt(np.maximum(np.diag(covariance), 0))

        for dose, column_index in dose_columns.items():
            reduced_rank = np.linalg.matrix_rank(
                np.delete(design, column_index, axis=1)
            )
            if reduced_rank == rank:
                unestimable_doses.add(dose)
                continue
            estimate = float(coefficients[column_index]) * estimate_scale
            standard_error = float(standard_errors[column_index]) * estimate_scale
            estimates[dose] = (
                estimate,
                estimate - 1.959963984540054 * standard_error,
                estimate + 1.959963984540054 * standard_error,
            )
        model_notes[booster_type] = ""

    return estimates, model_counts, model_notes, unestimable_doses


def _analyze_booster_dose_response(
    player_performance_df: pd.DataFrame,
    metric: Literal[
        "score", "kd_ratio", "rolling_win_rate", "battle_rating_delta"
    ],
    match_history_df: Optional[pd.DataFrame] = None,
    *,
    booster_service: BoosterService,
) -> pd.DataFrame | None:
    """Compare each observed nominal booster component with 0% using adjusted models."""
    graph_df = _prepare_booster_outcomes(
        player_performance_df,
        metric,
        match_history_df,
        booster_service=booster_service,
    )
    if graph_df is None:
        return None
    graph_df = graph_df.dropna(subset=["_outcome"]).copy()
    if graph_df.empty:
        print("No valid match outcomes available for booster dose-response analysis")
        return None

    graph_df.attrs["booster_metric"] = metric
    estimates, model_counts, model_notes, unestimable_doses = (
        _fit_adjusted_booster_model(graph_df)
    )
    if metric == "rolling_win_rate":
        effect_column = "Adjusted win-rate difference (pp)"
        effect_ci_column = "Adjusted 95% CI (pp)"
        outcome_column = "Win rate"
    elif metric == "battle_rating_delta":
        effect_column = "Adjusted BR-delta difference vs 0%"
        effect_ci_column = "Adjusted 95% CI for BR-delta difference"
        outcome_column = "Median BR delta (normalized)"
    else:
        effect_column = "Adjusted difference vs 0%"
        effect_ci_column = "Adjusted 95% CI"
        outcome_column = "Median outcome"
    table_columns = [
        "Booster",
        "Booster %",
        "Matches",
        "Booster instances",
        outcome_column,
        effect_column,
        effect_ci_column,
        "Model matches",
    ]
    rows = []
    for booster_type, booster_name in _BOOSTER_DISPLAY.items():
        level_column = f"_{booster_type}_component_counts"
        graph_df[level_column] = [
            _booster_component_counts(active_boosters, booster_type)
            for active_boosters in graph_df["_active_boosters"]
        ]
        levels = sorted(
            {
                level
                for component_counts in graph_df[level_column]
                for level in component_counts
            },
            key=lambda level: float(level.rstrip("%")),
        )
        for level in levels:
            instance_counts = graph_df[level_column].map(
                lambda component_counts: component_counts.get(level, 0)
            )
            group_mask = (
                graph_df[level_column].map(
                    lambda component_counts: sum(component_counts.values()) == 0
                )
                if level == "0%"
                else instance_counts.gt(0)
            )
            group = graph_df[group_mask]
            matches = len(group)
            booster_instances = int(instance_counts.sum())
            estimate = estimates.get((booster_type, level))
            if level == "0%":
                adjusted_effect = 0.0
                confidence_interval = "Reference"
            elif "0%" not in levels:
                adjusted_effect = float("nan")
                confidence_interval = "Not estimable: no 0% unboosted reference matches"
            elif (booster_type, level) in unestimable_doses:
                adjusted_effect = float("nan")
                confidence_interval = (
                    "Not estimable: component level is aliased with other predictors"
                )
            elif estimate is None:
                adjusted_effect = float("nan")
                confidence_interval = f"Not estimable: {model_notes[booster_type]}"
            else:
                adjusted_effect = estimate[0]
                confidence_interval = (
                    f"{_format_analysis_number(estimate[1])} to "
                    f"{_format_analysis_number(estimate[2])}"
                )
            rows.append(
                {
                    "Booster": booster_name,
                    "Booster %": level,
                    "Matches": matches,
                    "Booster instances": booster_instances,
                    (outcome_column): round(
                        float(
                            group["_outcome"].mean() * 100
                            if metric == "rolling_win_rate"
                            else group["_outcome"].median()
                        ),
                        3,
                    ),
                    effect_column: (
                        round(adjusted_effect, 3)
                        if pd.notna(adjusted_effect)
                        else float("nan")
                    ),
                    effect_ci_column: confidence_interval,
                    "Model matches": model_counts.get(booster_type, 0),
                }
            )
    return pd.DataFrame(rows, columns=table_columns)
