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
        ["player.country", "player.username", "player.wait_time"],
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
    heatmap_data = (
        df.groupby(["player.country", "player.battle_rating"])["player.wait_time"]
        .agg(["mean", "count"])
        .reset_index()
    )
    heatmap_data = heatmap_data[heatmap_data["count"] >= MINIMUM_ITEMS_FOR_PLOTTING]
    if heatmap_data.empty:
        print("Insufficient data for queue time heatmap")
        return None

    mean_pivot = heatmap_data.pivot(
        index="player.country", columns="player.battle_rating", values="mean"
    ).reindex(index=available_countries, columns=available_brs)
    count_pivot = (
        heatmap_data.pivot(
            index="player.country", columns="player.battle_rating", values="count"
        )
        .reindex(index=available_countries, columns=available_brs)
        .fillna(0)
    )

    hover_text = []
    for i, country in enumerate(available_countries):
        row_text = []
        for j, br in enumerate(available_brs):
            mean_wait = mean_pivot.iloc[i, j]
            count = count_pivot.iloc[i, j]
            if pd.isna(mean_wait) or count < MINIMUM_ITEMS_FOR_PLOTTING:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Insufficient data (< {MINIMUM_ITEMS_FOR_PLOTTING} player-replays)"
                )
            else:
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Player Battle Rating: {br:.1f}<br>"
                    + f"Average Queue Time: {mean_wait:.1f} seconds<br>"
                    + f"Player-Replays: {int(count)}"
                )
        hover_text.append(row_text)

    fig = go.Figure(
        data=go.Heatmap(
            z=mean_pivot.values,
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

    title_filters = OrderedDict()
    title_filters["Player-Replays"] = str(len(df))
    title_filters["Unique Players"] = str(df["player.username"].nunique())
    if country_filters:
        title_filters[f"Countr{'y' if len(country_filters) == 1 else 'ies'}"] = ", ".join(
            country.value for country in country_filters
        )
    title = title_builder.build_title(
        "Average Queue Time (seconds) by Country and Player Battle Rating",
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
            mean_wait = mean_pivot.iloc[i, j]
            count = count_pivot.iloc[i, j]
            if not pd.isna(mean_wait) and count >= MINIMUM_ITEMS_FOR_PLOTTING:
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
