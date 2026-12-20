from collections import OrderedDict

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from src.replay_data_explorer.configuration.graph_configuration import (
    PLOTLY_COLOR_SCALE,
)
from src.replay_data_explorer.graphs.initialization import (
    ensure_visible_plot_title,
    get_br_limited_graph_data,
    get_battle_rating_category_axis_options,
    get_graph_width,
    title_builder,
)

_MINIMUM_REPLAYS_PER_SIDE = 5


@ensure_visible_plot_title
def create_heatmap_mean_lineup_br_delta_difference_by_country_and_player_br(
    global_performance_df: pd.DataFrame,
    *,
    player_name: str,
    country_filters=None,
):
    """Compare all players' lineup BR deltas in the author's matches by team."""
    if not player_name:
        raise ValueError("player_name is required for the mean lineup BR delta heatmap")
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    match_players, _ = get_br_limited_graph_data(
        global_performance_df,
        [
            "session_id",
            "player.username",
            "player.team",
            "player.country",
            "player.battle_rating",
            "player.mean_battle_rating",
        ],
        battle_rating_column="player.battle_rating",
    )
    match_players = match_players.dropna(
        subset=["session_id", "player.team"]
    ).copy()
    if match_players.empty:
        print("No lineup battle rating data available for plotting")
        return None

    match_players["player.battle_rating"] = pd.to_numeric(
        match_players["player.battle_rating"], errors="raise"
    )
    match_players["player.mean_battle_rating"] = pd.to_numeric(
        match_players["player.mean_battle_rating"], errors="coerce"
    )
    match_players["battle_rating"] = pd.to_numeric(
        match_players["battle_rating"], errors="coerce"
    )
    match_players = match_players.loc[
        match_players["player.mean_battle_rating"].notna()
        & (match_players["player.mean_battle_rating"] > 0)
        & match_players["battle_rating"].notna()
        & (match_players["battle_rating"] > 0)
    ].copy()
    if match_players.empty:
        print("No valid lineup battle rating data available for plotting")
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
    match_players = match_players.merge(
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

    match_players["_mean_lineup_br_delta"] = (
        match_players["player.mean_battle_rating"] - match_players["battle_rating"]
    )
    side_stats = (
        match_players.groupby(
            ["player.country", "player.battle_rating", "_side"],
            as_index=False,
            observed=True,
        )
        .agg(
            mean_delta=("_mean_lineup_br_delta", "mean"),
            player_appearances=("_mean_lineup_br_delta", "size"),
            replay_count=("session_id", "nunique"),
            players=("player.username", "nunique"),
        )
    )
    ally_stats = side_stats.loc[side_stats["_side"] == "Allies"].drop(
        columns="_side"
    )
    ally_stats = ally_stats.rename(
        columns={
            "mean_delta": "ally_mean_delta",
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
            "mean_delta": "enemy_mean_delta",
            "player_appearances": "enemy_player_appearances",
            "replay_count": "enemy_replay_count",
            "players": "enemy_players",
        }
    )
    grouping_columns = ["player.country", "player.battle_rating"]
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

    summary["delta_difference"] = (
        summary["ally_mean_delta"] - summary["enemy_mean_delta"]
    )
    available_countries = sorted(summary["player.country"].unique(), reverse=True)
    available_brs = sorted(summary["player.battle_rating"].unique())
    difference_pivot = summary.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="delta_difference",
    ).reindex(index=available_countries, columns=available_brs)
    minimum_difference = float(summary["delta_difference"].min())
    maximum_difference = float(summary["delta_difference"].max())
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
                + "Mean Lineup BR Delta Difference "
                + f"(Author's Team - Enemies): {stats['delta_difference']:.2f}<br>"
                + "Author's Team Mean Lineup BR Delta: "
                + f"{stats['ally_mean_delta']:.2f} "
                + f"({stats['ally_player_appearances']} appearances in "
                + f"{stats['ally_replay_count']} replays)<br>"
                + "Enemies' Mean Lineup BR Delta: "
                + f"{stats['enemy_mean_delta']:.2f} "
                + f"({stats['enemy_player_appearances']} appearances in "
                + f"{stats['enemy_replay_count']} replays)"
            )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=difference_pivot.values,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            zmin=minimum_difference,
            zmax=maximum_difference,
            colorbar=dict(
                title=dict(
                    text="Author's Team - Enemies<br>(BR points)",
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
    title_filters["Min replays per side"] = _MINIMUM_REPLAYS_PER_SIDE
    if country_filters:
        title_filters[
            f"Countr{'y' if len(country_filters) == 1 else 'ies'}"
        ] = ", ".join(country_values)
    title = title_builder.build_title(
        "Mean Lineup BR Delta Difference: Author's Team vs Enemies",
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
            difference = difference_pivot.iloc[i, j]
            if not pd.isna(difference):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{difference:.2f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
