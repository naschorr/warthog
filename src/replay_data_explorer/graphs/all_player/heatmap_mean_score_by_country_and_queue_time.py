from typing import Literal

from src.replay_data_explorer.graphs.initialization import *


QUEUE_TIME_BUCKET_MINUTES = 30
QUEUE_TIME_BUCKETS = tuple(range(0, 24 * 60, QUEUE_TIME_BUCKET_MINUTES))


@ensure_visible_plot_title
def create_heatmap_mean_score_by_country_and_queue_time(
    global_performance_df: pd.DataFrame,
    *,
    day_filter: Literal["all", "weekdays", "weekends"] = "all",
):
    """Create an all-player mean-score heatmap by country and queue start time."""
    if day_filter not in {"all", "weekdays", "weekends"}:
        raise ValueError("day_filter must be 'all', 'weekdays', or 'weekends'")
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    required_columns = [
        "session_id",
        "start_time",
        "player.country",
        "player.username",
        "player.score",
        "player.wait_time",
    ]
    missing_columns = [
        column for column in required_columns if column not in global_performance_df
    ]
    if missing_columns:
        raise ValueError(
            f"Performance data is missing required columns: {missing_columns}"
        )

    df = filter_to_country_graph_rows(
        global_performance_df.loc[:, required_columns].copy()
    )
    df["start_time"] = pd.to_datetime(df["start_time"], errors="coerce")
    df["player.score"] = pd.to_numeric(df["player.score"], errors="coerce")
    df["player.wait_time"] = pd.to_numeric(df["player.wait_time"], errors="coerce")
    valid_rows = (
        df["start_time"].notna()
        & df["player.score"].notna()
        & np.isfinite(df["player.score"])
        & df["player.wait_time"].notna()
        & np.isfinite(df["player.wait_time"])
        & (df["player.wait_time"] >= 0)
    )
    df = df.loc[valid_rows].copy()
    if df.empty:
        print("No valid queue start times or player scores available for plotting")
        return None

    df["_queue_start_time"] = df["start_time"] - pd.to_timedelta(
        df["player.wait_time"], unit="ms"
    )
    if day_filter == "weekdays":
        df = df[df["_queue_start_time"].dt.day_of_week < 5].copy()
    elif day_filter == "weekends":
        df = df[df["_queue_start_time"].dt.day_of_week >= 5].copy()
    if df.empty:
        print(f"No valid queue start times available for {day_filter}")
        return None

    queue_start_times = df["_queue_start_time"]
    minutes_after_midnight = (
        queue_start_times.dt.hour * 60 + queue_start_times.dt.minute
    )
    df["_queue_time_bucket"] = (
        minutes_after_midnight // QUEUE_TIME_BUCKET_MINUTES
    ) * QUEUE_TIME_BUCKET_MINUTES

    countries = sorted(df["player.country"].unique(), reverse=True)
    bucket_labels = [
        f"{minutes // 60:02}:{minutes % 60:02}" for minutes in QUEUE_TIME_BUCKETS
    ]
    grouped = (
        df.groupby(["player.country", "_queue_time_bucket"]).agg(
            mean_score=("player.score", "mean"),
            player_appearances=("player.score", "size"),
            replays=("session_id", "nunique"),
            players=("player.username", "nunique"),
        )
        .reset_index()
    )
    mean_scores = (
        grouped.pivot(
            index="player.country",
            columns="_queue_time_bucket",
            values="mean_score",
        )
        .reindex(index=countries, columns=QUEUE_TIME_BUCKETS)
    )
    counts = (
        grouped.pivot(
            index="player.country",
            columns="_queue_time_bucket",
            values="player_appearances",
        )
        .reindex(index=countries, columns=QUEUE_TIME_BUCKETS)
        .fillna(0)
    )
    replay_counts = (
        grouped.pivot(
            index="player.country",
            columns="_queue_time_bucket",
            values="replays",
        )
        .reindex(index=countries, columns=QUEUE_TIME_BUCKETS)
        .fillna(0)
    )
    player_counts = (
        grouped.pivot(
            index="player.country",
            columns="_queue_time_bucket",
            values="players",
        )
        .reindex(index=countries, columns=QUEUE_TIME_BUCKETS)
        .fillna(0)
    )
    visible_mean_scores = mean_scores.where(counts >= MINIMUM_ITEMS_FOR_PLOTTING)

    hover_text = []
    annotations = []
    for row_index, country in enumerate(countries):
        row_text = []
        for column_index, (bucket, bucket_label) in enumerate(
            zip(QUEUE_TIME_BUCKETS, bucket_labels)
        ):
            score = visible_mean_scores.loc[country, bucket]
            replay_count = int(replay_counts.loc[country, bucket])
            player_count = int(player_counts.loc[country, bucket])
            if pd.isna(score):
                row_text.append(
                    f"Country: {country}<br>"
                    + f"Queue Start Time: {bucket_label}<br>"
                    + f"Insufficient data (< {MINIMUM_ITEMS_FOR_PLOTTING} player appearances)<br>"
                    + f"{replay_count} replays with {player_count} players"
                )
                continue

            row_text.append(
                f"Country: {country}<br>"
                + f"Queue Start Time: {bucket_label}<br>"
                + f"Average Score: {score:.0f}<br>"
                + f"{replay_count} replays with {player_count} players"
            )
            annotations.append(
                dict(
                    x=column_index,
                    y=row_index,
                    text=f"{score:.0f}",
                    showarrow=False,
                    font=dict(color="white", size=10),
                    xanchor="center",
                    yanchor="middle",
                )
            )
        hover_text.append(row_text)

    day_filter_title = {
        "all": "All Days",
        "weekdays": "Weekdays",
        "weekends": "Weekends",
    }[day_filter]
    title = (
        f"Average Score by Country and Queue Start Time ({day_filter_title})"
        "<br><span style='font-size: 12px;'>"
        f"({df['session_id'].nunique():,} replays with "
        f"{df['player.username'].nunique():,} players)"
        "</span>"
    )
    figure = go.Figure(
        data=go.Heatmap(
            z=visible_mean_scores.values,
            x=bucket_labels,
            y=countries,
            colorscale=PLOTLY_COLOR_SCALE,
            hovertemplate="%{customdata}<extra></extra>",
            customdata=hover_text,
            showscale=True,
            colorbar=dict(
                title=dict(text="Average Score", font=dict(size=12)),
                tickfont=dict(size=10),
            ),
        )
    )
    figure.update_layout(
        title={"text": title, "x": 0.5, "xanchor": "center", "font": {"size": 16}},
        xaxis=dict(
            title="Queue Start Time (local replay time)",
            side="bottom",
            categoryorder="array",
            categoryarray=bucket_labels,
            tickfont=dict(size=9),
        ),
        yaxis=dict(title="Country", side="left"),
        width=max(get_graph_width("heatmap"), len(bucket_labels) * 40),
        height=max(400, len(countries) * 60),
        plot_bgcolor="white",
        margin=dict(l=100, r=100, t=80, b=100),
        annotations=annotations,
    )
    return figure
