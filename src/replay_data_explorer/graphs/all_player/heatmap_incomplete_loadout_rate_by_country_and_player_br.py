from src.replay_data_explorer.graphs.initialization import *
from src.replay_data_explorer.graphs.all_player.incomplete_lineup_shared import (
    prepare_incomplete_lineup_data,
)


@ensure_visible_plot_title
def create_heatmap_incomplete_loadout_rate_by_country_and_player_br(
    global_performance_df: pd.DataFrame,
    *,
    max_lineup_size: int = 4,
    country_filters=None,
):
    """Create a heatmap of incomplete-lineup rates by country and player BR."""
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    df = prepare_incomplete_lineup_data(
        global_performance_df,
        max_lineup_size=max_lineup_size,
        country_filters=country_filters,
    )
    if df.empty:
        print("No valid lineup data available for plotting")
        return None

    heatmap_data = (
        df.groupby(["player.country", "player.battle_rating"])
        .agg(
            incomplete_rate=("_incomplete_lineup", "mean"),
            player_appearances=("_incomplete_lineup", "size"),
            replays=("session_id", "nunique"),
            players=("player.username", "nunique"),
        )
        .reset_index()
    )
    if not (
        heatmap_data["player_appearances"] >= MINIMUM_ITEMS_FOR_PLOTTING
    ).any():
        print("Insufficient data for incomplete-lineup heatmap")
        return None

    available_countries = sorted(df["player.country"].unique(), reverse=True)
    available_brs = sorted(df["player.battle_rating"].unique())
    rate_pivot = heatmap_data.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="incomplete_rate",
    ).reindex(index=available_countries, columns=available_brs)
    count_pivot = (
        heatmap_data.pivot(
            index="player.country",
            columns="player.battle_rating",
            values="player_appearances",
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    replay_pivot = (
        heatmap_data.pivot(
            index="player.country",
            columns="player.battle_rating",
            values="replays",
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    player_pivot = (
        heatmap_data.pivot(
            index="player.country",
            columns="player.battle_rating",
            values="players",
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    visible_rate_pivot = rate_pivot.where(
        count_pivot >= MINIMUM_ITEMS_FOR_PLOTTING
    )
    min_rate = float(visible_rate_pivot.min().min() * 100)
    max_rate = float(visible_rate_pivot.max().max() * 100)

    hover_text = []
    for i, country in enumerate(available_countries):
        row_text = []
        for j, br in enumerate(available_brs):
            rate = visible_rate_pivot.iloc[i, j]
            appearances = int(count_pivot.iloc[i, j])
            replays = int(replay_pivot.iloc[i, j])
            players = int(player_pivot.iloc[i, j])
            if pd.isna(rate):
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Insufficient data (< {MINIMUM_ITEMS_FOR_PLOTTING} player appearances)<br>"
                    + f"{replays} replays with {players} players"
                )
            else:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Incomplete Lineup Rate: {rate:.1%}<br>"
                    + f"Player Appearances: {appearances}<br>"
                    + f"{replays} replays with {players} players"
                )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=visible_rate_pivot.values * 100,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            zmin=min_rate,
            zmax=max_rate,
            colorbar=dict(
                title=dict(text="Incomplete Lineup Rate (%)", font=dict(size=12)),
                tickfont=dict(size=10),
            ),
        )
    )

    title_filters = OrderedDict()
    title_filters["Replays"] = df["session_id"].nunique()
    title_filters["Players"] = df["player.username"].nunique()
    title_filters["Max Lineup Size"] = (
        f"{max_lineup_size} vehicle"
        + ("" if max_lineup_size == 1 else "s")
    )
    if country_filters:
        title_filters[
            f"Countr{'y' if len(country_filters) == 1 else 'ies'}"
        ] = ", ".join(country.value for country in country_filters)
    title = title_builder.build_title(
        "Incomplete Lineup Rate by Country and Player Battle Rating",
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
        for j, _ in enumerate(available_brs):
            rate = visible_rate_pivot.iloc[i, j]
            if not pd.isna(rate):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{rate * 100:.1f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
