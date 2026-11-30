from datetime import timedelta
from collections import OrderedDict
from typing import Optional

import pandas as pd

from src.replay_data_explorer.graphs.initialization import *


def _count_vehicle_kills(kills: object, vehicle_internal_name: str) -> int:
    if not isinstance(kills, dict):
        return 0

    kill_details = kills.get("vehicles")
    if not isinstance(kill_details, list):
        return 0

    return sum(
        1
        for detail in kill_details
        if isinstance(detail, dict) and detail.get("killer_vehicle") == vehicle_internal_name
    )


def _count_vehicle_deaths(deaths: object, vehicle_internal_name: str) -> int:
    if not isinstance(deaths, dict):
        return 0

    death_details = deaths.get("vehicles")
    if not isinstance(death_details, list):
        return 0

    return sum(
        1
        for detail in death_details
        if isinstance(detail, dict) and detail.get("victim_vehicle") == vehicle_internal_name
    )


def _lineup_contains_vehicle(lineup: object, vehicle_internal_name: str) -> bool:
    if isinstance(lineup, list):
        return vehicle_internal_name in lineup
    if isinstance(lineup, str):
        return vehicle_internal_name in lineup
    return False


def _calculate_team_avg_scores(player_df: pd.DataFrame, global_df: pd.DataFrame) -> list[float | None]:
    if global_df.empty:
        return [None] * len(player_df)

    team_avg_scores: list[float | None] = []
    for _, row in player_df.iterrows():
        session_id = row["session_id"]
        player_team = row["player.team"]
        player_username = row["player.username"]

        teammates = global_df.loc[
            (global_df["session_id"] == session_id)
            & (global_df["player.team"] == player_team)
            & (global_df["player.username"] != player_username)
        ]

        team_avg_scores.append(float(teammates["player.score"].mean()) if len(teammates) > 0 else None)

    return team_avg_scores


@ensure_visible_plot_title
def create_line_pvkv2_performance_comparison(
    player_performance_df: pd.DataFrame,
    global_performance_df: pd.DataFrame,
    *,
    player_name: Optional[str] = None,
    change_date: str = "2026-04-27",
    vehicle_internal_name: str = "sw_pvkv_II",
    rolling_window: int = 10,
):
    if player_performance_df.empty:
        print("No performance data available for plotting")
        return go.Figure()

    df, _ = get_br_limited_graph_data(
        player_performance_df,
        [
            "session_id",
            "status",
            "start_time",
            "player.lineup",
            "player.team",
            "player.username",
            "player.score",
            "player.kills",
            "player.deaths",
        ],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )

    if not pd.api.types.is_datetime64_any_dtype(df["start_time"]):
        df["start_time"] = pd.to_datetime(df["start_time"])
    if df["start_time"].dt.tz is not None:
        df["start_time"] = df["start_time"].dt.tz_localize(None)

    df = df.sort_values("start_time").reset_index(drop=True)
    df = df[df["player.lineup"].apply(lambda lineup: _lineup_contains_vehicle(lineup, vehicle_internal_name))]

    if df.empty:
        print(f"No player battles found with vehicle {vehicle_internal_name}")
        return go.Figure()

    df["battle_index"] = range(len(df))
    df["team_avg_score"] = _calculate_team_avg_scores(df, global_performance_df)
    df = df.dropna(subset=["team_avg_score"]).reset_index(drop=True)
    if df.empty:
        print("No valid team average data available for plotting")
        return go.Figure()

    df["_vehicle_kills"] = df["player.kills"].map(
        lambda kills: _count_vehicle_kills(kills, vehicle_internal_name)
    )
    df["_vehicle_deaths"] = df["player.deaths"].map(
        lambda deaths: _count_vehicle_deaths(deaths, vehicle_internal_name)
    )
    df["kd_ratio"] = df["_vehicle_kills"].astype(float)
    has_vehicle_deaths = df["_vehicle_deaths"] > 0
    df.loc[has_vehicle_deaths, "kd_ratio"] = (
        df.loc[has_vehicle_deaths, "_vehicle_kills"] / df.loc[has_vehicle_deaths, "_vehicle_deaths"]
    )

    df["score_diff"] = df["player.score"] - df["team_avg_score"]
    df["player.battle_rating_delta"] = df["player.battle_rating"] - df["battle_rating"]
    df["rolling_score_diff"] = df["score_diff"].rolling(window=rolling_window, min_periods=1).mean()
    df["cumulative_score_diff"] = df["score_diff"].expanding().mean()

    df_counted = df[df["status"].isin(["success", "fail"])].copy()
    if df_counted.empty:
        print("No win/loss data available for Pvkv II plotting")
        return go.Figure()

    df_counted["date"] = df_counted["start_time"].dt.date
    df_counted["is_win"] = (df_counted["status"] == "success").astype(int)
    df_counted["rolling_win_rate"] = df_counted["is_win"].rolling(window=rolling_window, min_periods=1).mean() * 100
    df_counted["cumulative_win_rate"] = df_counted["is_win"].expanding().mean() * 100

    change_ts = pd.to_datetime(change_date)
    if change_ts.tz is not None:
        change_ts = change_ts.tz_localize(None)
    after_change = df[df["start_time"] >= change_ts]
    change_index = int(after_change.iloc[0]["battle_index"]) if not after_change.empty else len(df) - 1
    change_label = change_ts.date().isoformat()

    total_battles = len(df)
    step = max(7, total_battles // 7)
    label_indices = list(range(0, total_battles, step))
    if label_indices[-1] != total_battles - 1:
        label_indices.append(total_battles - 1)
    tickvals = [df.iloc[i]["battle_index"] for i in label_indices]
    ticktext = [str(df.iloc[i]["start_time"].date()) for i in label_indices]

    fig = make_subplots(
        rows=5,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=[
            "Pvkv II Score",
            "Score Relative to Team Mean",
            "Win Rate",
            "BR Relative to Match",
            "Pvkv II K/D Ratio per Match",
        ],
    )

    fig.add_trace(
        go.Scatter(
            x=df["battle_index"],
            y=df["player.score"],
            mode="lines+markers",
            name="Score",
            line=dict(color=PLOTLY_SINGLE_COLOR, width=2),
            marker=dict(size=6, color=PLOTLY_SINGLE_COLOR),
            customdata=df[["start_time", "session_id", "player.battle_rating"]],
            hovertemplate=(
                "<b>Score</b><br>Date: %{customdata[0]}<br>Score: %{y:.0f}<br>Player BR: %{customdata[2]:.1f}<br>Session: %{customdata[1]}<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df["battle_index"],
            y=df["rolling_score_diff"],
            mode="lines+markers",
            name=f"Rolling ({rolling_window})",
            line=dict(color="#1f77b4", width=2),
            marker=dict(size=4, color="#1f77b4"),
            customdata=df[["start_time", "score_diff", "player.score", "team_avg_score"]],
            hovertemplate=(
                "<b>Rolling Score Diff</b><br>Date: %{customdata[0]}<br>Rolling: %{y:.0f}<br>Diff: %{customdata[1]:.0f}<br>Score: %{customdata[2]:.0f}<br>Team Avg: %{customdata[3]:.0f}<extra></extra>"
            ),
        ),
        row=2,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df["battle_index"],
            y=df["score_diff"],
            mode="lines",
            name="Raw Score Diff",
            line=dict(color="#7f7f7f", width=1, dash="dot"),
            showlegend=True,
        ),
        row=2,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df_counted["battle_index"],
            y=df_counted["rolling_win_rate"],
            mode="lines+markers",
            name=f"Rolling Win Rate ({rolling_window})",
            line=dict(color="#2ca02c", width=2),
            marker=dict(size=4, color="#2ca02c"),
            customdata=df_counted[["start_time", "status"]],
            hovertemplate=(
                "<b>Rolling Win Rate</b><br>Date: %{customdata[0]}<br>Win Rate: %{y:.1f}%<br>Result: %{customdata[1]}<extra></extra>"
            ),
        ),
        row=3,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df_counted["battle_index"],
            y=df_counted["cumulative_win_rate"],
            mode="lines",
            name="Cumulative Win Rate",
            line=dict(color="#9467bd", width=1.5, dash="dot"),
        ),
        row=3,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df["battle_index"],
            y=df["player.battle_rating_delta"],
            mode="lines+markers",
            name="BR Delta",
            line=dict(color="#d62728", width=2),
            marker=dict(size=5, color="#d62728"),
            customdata=df[["start_time", "player.battle_rating", "battle_rating"]],
            hovertemplate=(
                "<b>BR Relative</b><br>Date: %{customdata[0]}<br>Player BR: %{customdata[1]:.1f}<br>Match BR: %{customdata[2]:.1f}<br>Delta: %{y:.2f}<extra></extra>"
            ),
        ),
        row=4,
        col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=df["battle_index"],
            y=df["kd_ratio"],
            mode="lines+markers",
            name="Pvkv II K/D",
            line=dict(color="#d95f02", width=2),
            marker=dict(size=5, color="#d95f02"),
            customdata=df[["start_time", "session_id", "_vehicle_kills", "_vehicle_deaths"]],
            hovertemplate=(
                "<b>Pvkv II K/D from replay event details</b><br>Date: %{customdata[0]}<br>K/D: %{y:.2f}<br>"
                "Pvkv II kills: %{customdata[2]}<br>Pvkv II deaths: %{customdata[3]}<br>"
                "Session: %{customdata[1]}<extra></extra>"
            ),
        ),
        row=5,
        col=1,
    )

    fig.add_shape(
        type="line",
        x0=change_index,
        x1=change_index,
        y0=0,
        y1=1,
        xref="x",
        yref="paper",
        line=dict(color="black", dash="dash", width=2),
    )
    fig.add_annotation(
        x=change_index,
        y=1,
        xref="x",
        yref="paper",
        xanchor="left",
        yanchor="bottom",
        text=f"BR change: {change_label}",
        showarrow=False,
        font=dict(size=11, color="black"),
    )

    title_filters: OrderedDict[str, str | None] = OrderedDict()
    if player_name:
        title_filters["Player"] = player_name
    title_filters["Vehicle"] = "Pvkv II"
    title_filters["Battles"] = str(len(df))
    title = title_builder.build_title("Pvkv II Performance Comparison", filters=title_filters)

    fig.update_layout(
        title=dict(text=title, x=0.5, xanchor="center", font=dict(size=18)),
        xaxis=dict(
            title="Battle Timeline (Pvkv II Matches)",
            tickvals=tickvals,
            ticktext=ticktext,
            tickangle=45,
            gridcolor="lightgray",
            gridwidth=1,
            zeroline=False,
            range=[0, total_battles - 1],
        ),
        yaxis=dict(title="Score", gridcolor="lightgray", gridwidth=1, zeroline=False),
        yaxis2=dict(title="Score Relative to Team Mean", gridcolor="lightgray", gridwidth=1, zeroline=False),
        yaxis3=dict(
            title="Win Rate (%)", gridcolor="lightgray", gridwidth=1, range=[0, 100], ticksuffix="%", zeroline=False
        ),
        yaxis4=dict(title="BR Delta", gridcolor="lightgray", gridwidth=1, zeroline=False),
        yaxis5=dict(title="Pvkv II K/D Ratio", gridcolor="lightgray", gridwidth=1, rangemode="tozero", zeroline=False),
        plot_bgcolor="white",
        height=1300,
        legend=dict(orientation="h", yanchor="bottom", y=-0.1, xanchor="center", x=0.5),
        margin=dict(t=120, b=120),
        hovermode="closest",
    )
    fig.update_xaxes(matches="x")
    return fig
