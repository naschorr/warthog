from collections import OrderedDict

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_COLOR_SCALE,
)
from src.replay_data_explorer.graphs.all_player.incomplete_lineup_shared import (
    prepare_incomplete_lineup_data,
)
from src.replay_data_explorer.graphs.initialization import (
    ensure_visible_plot_title,
    get_battle_rating_category_axis_options,
    get_graph_width,
    title_builder,
)

_MINIMUM_REPLAYS_PER_SIDE = 5


@ensure_visible_plot_title
def create_heatmap_incomplete_lineup_rate_delta_by_country_and_player_br(
    global_performance_df: pd.DataFrame,
    *,
    player_name: str,
    max_lineup_size: int = 4,
    country_filters=None,
):
    """Compare lineup rates for all players in the author's matches by team."""
    if not player_name:
        raise ValueError("player_name is required for the incomplete-lineup delta heatmap")
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    match_players = prepare_incomplete_lineup_data(
        global_performance_df,
        max_lineup_size=max_lineup_size,
        additional_columns=("player.team",),
    )
    if match_players.empty:
        print("No valid lineup data available for plotting")
        return None

    author_sessions = (
        global_performance_df.loc[
            global_performance_df["player.username"] == player_name,
            ["session_id", "player.team"],
        ]
        .dropna(subset=["session_id", "player.team"])
        .drop_duplicates()
    )
    if author_sessions.empty:
        print(f"No valid replay sessions found for player {player_name}")
        return None
    if author_sessions["session_id"].duplicated().any():
        raise ValueError(
            f"Expected one author team per session for {player_name}"
        )

    author_sessions = author_sessions.rename(columns={"player.team": "author_team"})
    match_players = match_players.dropna(subset=["player.team"]).merge(
        author_sessions,
        on="session_id",
        how="inner",
        validate="many_to_one",
    )
    if match_players.empty:
        print(f"No valid lineup data found in replays for player {player_name}")
        return None

    match_players["_side"] = np.where(
        match_players["player.team"] == match_players["author_team"],
        "Allies",
        "Enemies",
    )
    if country_filters:
        country_values = [country.value for country in country_filters]
        match_players = match_players.loc[
            match_players["player.country"].isin(country_values)
        ].copy()
    if match_players.empty:
        print("No valid lineup data available after filtering")
        return None

    grouping_columns = ["player.country", "player.battle_rating"]
    side_stats = (
        match_players.groupby(
            [*grouping_columns, "_side"], as_index=False, observed=True
        )
        .agg(
            incomplete_rate=("_incomplete_lineup", "mean"),
            player_appearances=("_incomplete_lineup", "size"),
            replay_count=("session_id", "nunique"),
            players=("player.username", "nunique"),
        )
        .reset_index(drop=True)
    )
    ally_stats = side_stats.loc[side_stats["_side"] == "Allies"].drop(
        columns="_side"
    )
    ally_stats = ally_stats.rename(
        columns={
            "incomplete_rate": "ally_incomplete_rate",
            "player_appearances": "ally_player_appearances",
            "replay_count": "ally_replay_count",
            "players": "ally_players",
        }
    )
    enemy_stats = side_stats.loc[side_stats["_side"] == "Enemies"].drop(
        columns="_side"
    )
    enemy_stats = enemy_stats.rename(
        columns={
            "incomplete_rate": "enemy_incomplete_rate",
            "player_appearances": "enemy_player_appearances",
            "replay_count": "enemy_replay_count",
            "players": "enemy_players",
        }
    )
    summary = ally_stats.merge(
        enemy_stats,
        on=grouping_columns,
        how="inner",
        validate="one_to_one",
    )
    summary = summary.loc[
        (summary["ally_replay_count"] >= _MINIMUM_REPLAYS_PER_SIDE)
        & (summary["enemy_replay_count"] >= _MINIMUM_REPLAYS_PER_SIDE)
    ].copy()
    if summary.empty:
        print(
            "No country and player battle-rating cells have at least "
            f"{_MINIMUM_REPLAYS_PER_SIDE} replays on both sides"
        )
        return None

    summary["rate_delta"] = (
        summary["ally_incomplete_rate"] - summary["enemy_incomplete_rate"]
    ) * 100
    available_countries = sorted(summary["player.country"].unique(), reverse=True)
    available_brs = sorted(summary["player.battle_rating"].unique())
    delta_pivot = summary.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="rate_delta",
    ).reindex(index=available_countries, columns=available_brs)
    minimum_delta = float(summary["rate_delta"].min())
    maximum_delta = float(summary["rate_delta"].max())
    stats_by_cell = {
        (row["player.country"], float(row["player.battle_rating"])): row
        for row in summary.to_dict("records")
    }

    hover_text = []
    for country in available_countries:
        row_text = []
        for br in available_brs:
            stats = stats_by_cell.get((country, float(br)))
            if stats is None:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + "No paired allied/enemy data with sufficient replays"
                )
                continue

            row_text.append(
                f"Country: {country}<br>"
                + f"Player Battle Rating: {br:.1f}<br>"
                + "Incomplete Lineup Rate Delta (Allies - Enemies): "
                + f"{stats['rate_delta']:.1f} percentage points<br>"
                + "Allied Incomplete Lineup Rate: "
                + f"{stats['ally_incomplete_rate']:.1%} "
                + f"({stats['ally_player_appearances']} appearances in "
                + f"{stats['ally_replay_count']} replays)<br>"
                + "Enemy Incomplete Lineup Rate: "
                + f"{stats['enemy_incomplete_rate']:.1%} "
                + f"({stats['enemy_player_appearances']} appearances in "
                + f"{stats['enemy_replay_count']} replays)"
            )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=delta_pivot.values,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            zmin=minimum_delta,
            zmax=maximum_delta,
            colorbar=dict(
                title=dict(
                    text="Allies - Enemies<br>(percentage points)",
                    font=dict(size=12),
                ),
                tickfont=dict(size=10),
            ),
        )
    )

    title_filters = OrderedDict()
    title_filters["Player"] = player_name
    title_filters["Replays"] = author_sessions["session_id"].nunique()
    title_filters["Players"] = match_players["player.username"].nunique()
    title_filters["Max Lineup Size"] = (
        f"{max_lineup_size} vehicle"
        + ("" if max_lineup_size == 1 else "s")
    )
    title_filters["Min replays per side"] = _MINIMUM_REPLAYS_PER_SIDE
    if country_filters:
        title_filters[
            f"Countr{'y' if len(country_filters) == 1 else 'ies'}"
        ] = ", ".join(country_values)
    title = title_builder.build_title(
        "Incomplete Lineup Difference: Author's Team vs Enemies",
        filters=title_filters,
    )

    fig.update_layout(
        title={"text": title, "x": 0.5, "xanchor": "center", "font": {"size": 16}},
        xaxis=dict(
            title="Player Battle Rating",
            side="bottom",
            tickangle=45 if len(available_brs) > 10 else 0,
            **get_battle_rating_category_axis_options(available_brs),
        ),
        yaxis=dict(title="Country", side="left"),
        width=max(get_graph_width("heatmap"), len(available_brs) * 40),
        height=max(400, len(available_countries) * 60),
        plot_bgcolor="white",
        margin=dict(l=100, r=100, t=80, b=100),
    )

    annotations = []
    for i, country in enumerate(available_countries):
        for j, br in enumerate(available_brs):
            delta = delta_pivot.iloc[i, j]
            if not pd.isna(delta):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{delta:.1f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
