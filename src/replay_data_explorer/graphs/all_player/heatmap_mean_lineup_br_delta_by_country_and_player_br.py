from src.replay_data_explorer.graphs.initialization import *


@ensure_visible_plot_title
def create_heatmap_mean_lineup_br_delta_by_country_and_player_br(
    global_performance_df: pd.DataFrame, *, country_filters=None
):
    """Create a heatmap of mean lineup-minus-match BR by country and player BR."""
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    df, _ = get_br_limited_graph_data(
        global_performance_df,
        [
            "session_id",
            "player.country",
            "player.username",
            "player.mean_battle_rating",
        ],
        battle_rating_column="player.battle_rating",
    )
    df["player.battle_rating"] = pd.to_numeric(df["player.battle_rating"], errors="raise")
    df["player.mean_battle_rating"] = pd.to_numeric(df["player.mean_battle_rating"], errors="coerce")
    df["battle_rating"] = pd.to_numeric(df["battle_rating"], errors="coerce")
    df = df[
        df["player.mean_battle_rating"].notna()
        & (df["player.mean_battle_rating"] > 0)
        & df["battle_rating"].notna()
        & (df["battle_rating"] > 0)
    ].copy()

    country_values = None
    if country_filters:
        country_values = [country.value for country in country_filters]
        df = df[df["player.country"].isin(country_values)]
    if df.empty:
        print("No valid lineup battle rating data available for plotting")
        return None

    df["_mean_lineup_br_delta"] = df["player.mean_battle_rating"] - df["battle_rating"]
    heatmap_data = (
        df.groupby(["player.country", "player.battle_rating"])
        .agg(
            mean_lineup_br=("player.mean_battle_rating", "mean"),
            mean_match_br=("battle_rating", "mean"),
            mean_br_delta=("_mean_lineup_br_delta", "mean"),
            player_appearances=("_mean_lineup_br_delta", "size"),
            replays=("session_id", "nunique"),
            players=("player.username", "nunique"),
        )
        .reset_index()
    )
    if not (heatmap_data["player_appearances"] >= MINIMUM_ITEMS_FOR_PLOTTING).any():
        print("Insufficient data for mean lineup BR delta heatmap")
        return None

    available_countries = sorted(df["player.country"].unique(), reverse=True)
    available_brs = sorted(df["player.battle_rating"].unique())
    delta_pivot = heatmap_data.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="mean_br_delta",
    ).reindex(index=available_countries, columns=available_brs)
    lineup_br_pivot = heatmap_data.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="mean_lineup_br",
    ).reindex(index=available_countries, columns=available_brs)
    match_br_pivot = heatmap_data.pivot(
        index="player.country",
        columns="player.battle_rating",
        values="mean_match_br",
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
    visible_delta_pivot = delta_pivot.where(count_pivot >= MINIMUM_ITEMS_FOR_PLOTTING)
    min_delta = float(visible_delta_pivot.min().min())
    max_delta = float(visible_delta_pivot.max().max())

    hover_text = []
    for i, country in enumerate(available_countries):
        row_text = []
        for j, br in enumerate(available_brs):
            delta = visible_delta_pivot.iloc[i, j]
            appearances = int(count_pivot.iloc[i, j])
            replays = int(replay_pivot.iloc[i, j])
            players = int(player_pivot.iloc[i, j])
            if pd.isna(delta):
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
                    + f"Mean Lineup BR: {lineup_br_pivot.iloc[i, j]:.2f}<br>"
                    + f"Mean Match BR: {match_br_pivot.iloc[i, j]:.2f}<br>"
                    + f"Mean Lineup BR Delta (Lineup - Match): {delta:.2f}<br>"
                    + f"Player Appearances: {appearances}<br>"
                    + f"{replays} replays with {players} players"
                )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=visible_delta_pivot.values,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            zmin=min_delta,
            zmax=max_delta,
            colorbar=dict(
                title=dict(text="Mean Lineup BR Delta", font=dict(size=12)),
                tickfont=dict(size=10),
            ),
        )
    )

    title_filters = OrderedDict()
    title_filters["Replays"] = df["session_id"].nunique()
    title_filters["Players"] = df["player.username"].nunique()
    if country_filters:
        title_filters[f"Countr{'y' if len(country_filters) == 1 else 'ies'}"] = ", ".join(country_values)
    title = title_builder.build_title(
        "Mean Lineup BR Delta by Country and Player Battle Rating",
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
            delta = visible_delta_pivot.iloc[i, j]
            if not pd.isna(delta):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{delta:.2f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
