from src.replay_data_explorer.graphs.initialization import *


@ensure_visible_plot_title
def create_heatmap_queue_time_by_country_and_br(
    global_performance_df: pd.DataFrame, *, country_filters=[]
):
    """Create a heatmap of average queue times by player country and battle rating."""
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    df, _ = get_br_limited_graph_data(
        global_performance_df,
        ["session_id", "player.country", "player.username", "player.wait_time"],
        battle_rating_column="player.battle_rating",
    )
    df["player.wait_time"] = (
        pd.to_numeric(df["player.wait_time"], errors="coerce") / 1000.0
    )
    df = df[df["player.wait_time"].notna() & (df["player.wait_time"] >= 0)]
    if df.empty:
        print("No valid queue time data available for plotting")
        return None

    available_countries = sorted(df["player.country"].dropna().unique(), reverse=True)
    available_brs = sorted(df["player.battle_rating"].dropna().unique())
    heatmap_data = df.groupby(
        ["player.country", "player.battle_rating"]
    ).agg(
        mean_wait=("player.wait_time", "mean"),
        player_appearances=("player.wait_time", "count"),
        replays=("session_id", "nunique"),
        players=("player.username", "nunique"),
    ).reset_index()
    if not (heatmap_data["player_appearances"] >= MINIMUM_ITEMS_FOR_PLOTTING).any():
        print("Insufficient data for queue time heatmap")
        return None

    mean_pivot = heatmap_data.pivot(
        index="player.country", columns="player.battle_rating", values="mean_wait"
    ).reindex(index=available_countries, columns=available_brs)
    appearance_count_pivot = (
        heatmap_data.pivot(
            index="player.country",
            columns="player.battle_rating",
            values="player_appearances",
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    replay_count_pivot = (
        heatmap_data.pivot(
            index="player.country", columns="player.battle_rating", values="replays"
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    player_count_pivot = (
        heatmap_data.pivot(
            index="player.country", columns="player.battle_rating", values="players"
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )
    visible_mean_pivot = mean_pivot.where(
        appearance_count_pivot >= MINIMUM_ITEMS_FOR_PLOTTING
    )

    hover_text = []
    for i, country in enumerate(available_countries):
        row_text = []
        for j, br in enumerate(available_brs):
            mean_wait = visible_mean_pivot.iloc[i, j]
            appearances = appearance_count_pivot.iloc[i, j]
            replay_count = int(replay_count_pivot.iloc[i, j])
            player_count = int(player_count_pivot.iloc[i, j])
            if (
                pd.isna(mean_wait)
                or appearances < MINIMUM_ITEMS_FOR_PLOTTING
            ):
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Insufficient data (< {MINIMUM_ITEMS_FOR_PLOTTING} player appearances)<br>"
                    + f"{replay_count} replays with {player_count} players"
                )
            else:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Average Queue Time: {mean_wait:.1f} seconds<br>"
                    + f"{replay_count} replays with {player_count} players"
                )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=visible_mean_pivot.values,
            x=[f"{br:.1f}" for br in available_brs],
            y=available_countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            colorbar=dict(
                title=dict(text="Average Queue Time (seconds)", font=dict(size=12)),
                tickfont=dict(size=10),
            ),
        )
    )

    subtitle = (
        f"{df['session_id'].nunique():,} replays with "
        f"{df['player.username'].nunique():,} players"
    )
    if country_filters:
        subtitle += "; " + ", ".join(country.value for country in country_filters)
    title = (
        "Average Queue Time (seconds) by Country and Player Battle Rating"
        "<br><span style='font-size: 12px;'>"
        f"({subtitle})"
        "</span>"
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
            mean_wait = mean_pivot.iloc[i, j]
            appearances = appearance_count_pivot.iloc[i, j]
            if (
                not pd.isna(mean_wait)
                and appearances >= MINIMUM_ITEMS_FOR_PLOTTING
            ):
                annotations.append(
                    dict(
                        x=j,
                        y=i,
                        text=f"{mean_wait:.1f}",
                        showarrow=False,
                        font=dict(color="white", size=10),
                        xanchor="center",
                        yanchor="middle",
                    )
                )
    fig.update_layout(annotations=annotations)

    return fig
