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

_ALL_QUEUE_COUNTRIES = "All author nations"
_MINIMUM_REPLAYS_PER_SIDE = 5


def _filter_low_count_cells(summary: pd.DataFrame) -> pd.DataFrame:
    if summary.empty:
        return summary
    return summary.loc[
        (summary["ally_replay_count"] >= _MINIMUM_REPLAYS_PER_SIDE)
        & (summary["enemy_replay_count"] >= _MINIMUM_REPLAYS_PER_SIDE)
    ].copy()


def _collect_author_match_scores(
    global_performance_df: pd.DataFrame, player_name: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    player_rows, _ = get_br_limited_graph_data(
        global_performance_df,
        [
            "session_id",
            "player.username",
            "player.team",
            "player.country",
            "player.score",
        ],
        battle_rating_column="battle_rating",
    )
    player_rows = player_rows.dropna(subset=["session_id", "player.team"]).copy()
    if player_rows.empty:
        return player_rows, pd.DataFrame()

    author_sessions = player_rows.loc[
        player_rows["player.username"] == player_name,
        [
            "session_id",
            "player.team",
            "battle_rating",
            "player.country",
        ],
    ].drop_duplicates()
    if author_sessions.empty:
        return player_rows.iloc[0:0].copy(), author_sessions
    if author_sessions["session_id"].duplicated().any():
        raise ValueError(
            f"Expected one author team, country, and match battle rating per session for {player_name}"
        )

    author_sessions = author_sessions.rename(
        columns={
            "player.team": "author_team",
            "battle_rating": "match_battle_rating",
            "player.country": "author_country",
        }
    )
    author_sessions["match_battle_rating"] = pd.to_numeric(
        author_sessions["match_battle_rating"], errors="raise"
    ).round(1)

    player_rows["player.score"] = pd.to_numeric(
        player_rows["player.score"], errors="coerce"
    )
    player_rows = player_rows.dropna(subset=["player.score"])
    match_players = player_rows.merge(
        author_sessions,
        on="session_id",
        how="inner",
        validate="many_to_one",
    )
    match_players["side"] = np.where(
        match_players["player.team"] == match_players["author_team"],
        "Allies",
        "Enemies",
    )
    return match_players, author_sessions


def _summarize_side_scores(
    match_players: pd.DataFrame, grouping_columns: list[str]
) -> pd.DataFrame:
    summary_columns = [
        *grouping_columns,
        "ally_mean_score",
        "enemy_mean_score",
        "score_delta",
        "ally_player_count",
        "enemy_player_count",
        "ally_replay_count",
        "enemy_replay_count",
    ]
    if match_players.empty:
        return pd.DataFrame(columns=summary_columns)

    side_stats = match_players.groupby(
        [*grouping_columns, "side"], as_index=False, observed=True
    ).agg(
        mean_score=("player.score", "mean"),
        player_count=("player.score", "count"),
        replay_count=("session_id", "nunique"),
    )

    summary = None
    for side, prefix in (("Allies", "ally"), ("Enemies", "enemy")):
        side_summary = side_stats.loc[side_stats["side"] == side].drop(columns="side")
        side_summary = side_summary.rename(
            columns={
                "mean_score": f"{prefix}_mean_score",
                "player_count": f"{prefix}_player_count",
                "replay_count": f"{prefix}_replay_count",
            }
        )
        summary = (
            side_summary
            if summary is None
            else summary.merge(
                side_summary,
                on=grouping_columns,
                how="outer",
                validate="one_to_one",
            )
        )

    if summary is None:
        return pd.DataFrame(columns=summary_columns)

    for side in ("ally", "enemy"):
        summary[f"{side}_player_count"] = (
            summary[f"{side}_player_count"].fillna(0).astype(int)
        )
        summary[f"{side}_replay_count"] = (
            summary[f"{side}_replay_count"].fillna(0).astype(int)
        )
    summary = summary.dropna(subset=["ally_mean_score", "enemy_mean_score"])
    summary["score_delta"] = summary["ally_mean_score"] - summary["enemy_mean_score"]
    return summary


def _format_queue_country_mix(author_sessions: pd.DataFrame) -> dict[float, str]:
    queue_counts = (
        author_sessions.groupby(["match_battle_rating", "author_country"])["session_id"]
        .nunique()
        .sort_index()
    )
    replay_totals = author_sessions.groupby("match_battle_rating")[
        "session_id"
    ].nunique()
    breakdowns = {}
    for battle_rating, counts in queue_counts.groupby(level="match_battle_rating"):
        total = int(replay_totals.loc[battle_rating])
        breakdowns[float(battle_rating)] = ", ".join(
            f"{country}: {count / total:.0%} ({int(count)} replays)"
            for (_, country), count in counts.items()
        )
    return breakdowns


def _format_queue_country_score_breakdown(
    summary: pd.DataFrame, country: str, match_battle_rating: float
) -> str:
    country_rows = summary.loc[
        (summary["queue_country_view"] != _ALL_QUEUE_COUNTRIES)
        & (summary["player.country"] == country)
        & (summary["match_battle_rating"] == match_battle_rating)
    ]
    if country_rows.empty:
        return "No author-nation-specific paired estimates"

    return "<br>".join(
        f"Author played as {row.queue_country_view}: {row.score_delta:.1f}"
        f" (allied {row.ally_mean_score:.1f}, enemy {row.enemy_mean_score:.1f};"
        f" {row.ally_player_count} allied/{row.enemy_player_count} enemy players"
        f" across {row.ally_replay_count}/{row.enemy_replay_count} replays)"
        for row in country_rows.sort_values("queue_country_view").itertuples()
    )


@ensure_visible_plot_title
def create_heatmap_country_team_score_delta(
    global_performance_df: pd.DataFrame, *, player_name: str
) -> go.Figure | None:
    """Compare each country's mean score on the author's team versus as opponents."""
    if not player_name:
        raise ValueError("player_name is required for the country team score heatmap")
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    match_players, author_sessions = _collect_author_match_scores(
        global_performance_df, player_name
    )
    if author_sessions.empty:
        print(f"No valid replay sessions found for player {player_name}")
        return None
    if match_players.empty:
        print(f"No scored players found in replays for player {player_name}")
        return None

    dimensions = ["player.country", "match_battle_rating"]
    all_country_summary = _filter_low_count_cells(
        _summarize_side_scores(match_players, dimensions)
    )
    if all_country_summary.empty:
        print(
            "No country and match battle-rating cells have at least "
            f"{_MINIMUM_REPLAYS_PER_SIDE} replays on both sides"
        )
        return None
    all_country_summary["queue_country_view"] = _ALL_QUEUE_COUNTRIES

    queue_country_summary = _filter_low_count_cells(
        _summarize_side_scores(match_players, [*dimensions, "author_country"])
    )
    author_nations = sorted(queue_country_summary["author_country"].unique())
    queue_country_summary = queue_country_summary.rename(
        columns={"author_country": "queue_country_view"}
    )
    summary = pd.concat([all_country_summary, queue_country_summary], ignore_index=True)

    available_countries = sorted(all_country_summary["player.country"].unique())
    available_brs = sorted(
        float(value) for value in all_country_summary["match_battle_rating"].unique()
    )
    br_labels = [f"{battle_rating:.1f}" for battle_rating in available_brs]
    queue_mix_by_br = _format_queue_country_mix(author_sessions)

    minimum_delta = float(summary["score_delta"].min())
    maximum_delta = float(summary["score_delta"].max())
    if minimum_delta == maximum_delta:
        padding = max(abs(minimum_delta) * 0.05, 1.0)
        minimum_delta -= padding
        maximum_delta += padding

    views = [(_ALL_QUEUE_COUNTRIES, all_country_summary)]
    views.extend(
        (
            f"Author played as {country}",
            queue_country_summary.loc[
                queue_country_summary["queue_country_view"] == country
            ],
        )
        for country in author_nations
    )

    figure = go.Figure()
    for view_index, (view_name, view_summary) in enumerate(views):
        rows_by_cell = {
            (row["player.country"], float(row["match_battle_rating"])): row
            for row in view_summary.to_dict("records")
        }
        z_values = []
        text_values = []
        hover_values = []
        for country in available_countries:
            z_row = []
            text_row = []
            hover_row = []
            for battle_rating, br_label in zip(available_brs, br_labels):
                stats = rows_by_cell.get((country, battle_rating))
                if stats is None:
                    z_row.append(None)
                    text_row.append("")
                    hover_row.append(
                        f"Country: {country}<br>Match BR: {br_label}"
                        "<br>No paired allied/enemy score observations"
                    )
                    continue

                score_delta = float(stats["score_delta"])
                z_row.append(score_delta)
                text_row.append(f"{score_delta:.1f}")
                queue_mix = queue_mix_by_br.get(battle_rating, "No replay data")
                hover = (
                    f"Country: {country}<br>"
                    f"Match BR: {br_label}<br>"
                    f"Score delta (allies - enemies): {score_delta:.1f}<br>"
                    f"Mean allied score: {stats['ally_mean_score']:.1f}"
                    f" ({stats['ally_player_count']} players in "
                    f"{stats['ally_replay_count']} replays)<br>"
                    f"Mean enemy score: {stats['enemy_mean_score']:.1f}"
                    f" ({stats['enemy_player_count']} players in "
                    f"{stats['enemy_replay_count']} replays)<br>"
                    f"Author nation mix at this match BR: {queue_mix}<br>"
                    "Score delta by author nation:<br>"
                    f"{_format_queue_country_score_breakdown(summary, country, battle_rating)}"
                )
                hover_row.append(hover)
            z_values.append(z_row)
            text_values.append(text_row)
            hover_values.append(hover_row)

        figure.add_trace(
            go.Heatmap(
                name=view_name,
                z=z_values,
                x=br_labels,
                y=available_countries,
                text=text_values,
                texttemplate="%{text}",
                textfont={"size": 10, "color": "white"},
                customdata=hover_values,
                hovertemplate="%{customdata}<extra></extra>",
                colorscale=PLOTLY_COLOR_SCALE,
                zmin=minimum_delta,
                zmax=maximum_delta,
                showscale=True,
                colorbar={
                    "title": {"text": "Allied - Enemy<br>Mean Score"},
                    "tickfont": {"size": 10},
                },
                visible=view_index == 0,
            )
        )

    title_filters = OrderedDict(
        [
            ("Player", player_name),
            ("Replays", str(author_sessions["session_id"].nunique())),
            ("Min replays per side", str(_MINIMUM_REPLAYS_PER_SIDE)),
        ]
    )
    title = title_builder.build_title(
        "Country Score Difference: Author's Team vs Enemies", filters=title_filters
    )
    buttons = [
        {
            "label": view_name,
            "method": "update",
            "args": [{"visible": [index == view_index for index in range(len(views))]}],
        }
        for view_index, (view_name, _) in enumerate(views)
    ]
    figure.update_layout(
        title={"text": title, "x": 0.5, "xanchor": "center", "font": {"size": 16}},
        xaxis={
            "title": "Match Battle Rating",
            "side": "bottom",
            "tickangle": 45 if len(available_brs) > 10 else 0,
            "categoryorder": "array",
            "categoryarray": br_labels,
            **get_battle_rating_category_axis_options(available_brs),
        },
        yaxis={
            "title": "Player Country",
            "side": "left",
            "categoryorder": "array",
            "categoryarray": available_countries,
            "autorange": "reversed",
        },
        updatemenus=[
            {
                "buttons": buttons,
                "direction": "down",
                "x": 1.02,
                "xanchor": "left",
                "y": 1.14,
                "yanchor": "top",
            }
        ],
        width=max(get_graph_width("heatmap"), len(available_brs) * 55),
        height=max(520, len(available_countries) * 48 + 200),
        margin={"l": 110, "r": 270, "t": 150, "b": 140},
        annotations=[
            {
                "text": (
                    "Positive means a higher mean score when allied with the author; "
                    "negative means a higher mean score as an opponent. "
                    "Player-level averages include the author and are observational."
                ),
                "xref": "paper",
                "yref": "paper",
                "x": 0.5,
                "y": -0.24,
                "xanchor": "center",
                "yanchor": "top",
                "showarrow": False,
                "font": {"size": 11},
            }
        ],
    )
    return figure
