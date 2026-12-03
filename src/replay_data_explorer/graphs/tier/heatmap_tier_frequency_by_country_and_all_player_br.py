from src.replay_data_explorer.graphs.initialization import *
from src.replay_data_explorer.graphs.tier.tier_frequency_heatmap_shared import (
    create_tier_frequency_heatmap,
)


@ensure_visible_plot_title
def create_heatmap_tier_frequency_by_country_and_all_player_br(
    global_performance_df: pd.DataFrame,
    *,
    country_filters: Optional[list[Country]] = None,
    min_appearances: int = 10,
):
    """Create a tier-frequency grid capped at each replay's BR."""
    if global_performance_df.empty:
        print("No performance data available for plotting")
        return None

    df, max_replay_br = get_br_limited_graph_data(
        global_performance_df,
        [
            "session_id",
            "player.username",
            "player.country",
            "player.tier_status",
        ],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )
    df = df.drop(columns=["battle_rating"])
    df = df[df["player.battle_rating"].notna() & df["player.tier_status"].notna()]
    if country_filters:
        df = df[
            df["player.country"].isin([country.value for country in country_filters])
        ]

    if df.empty:
        print("No tier data available after filtering")
        return None

    title_filters = OrderedDict()
    if max_replay_br is not None:
        title_filters["Max Replay BR"] = f"{max_replay_br:.1f}"
    title_filters["Min Appearances"] = str(min_appearances)
    title_filters["Players"] = str(len(df))
    title_filters["Unique Players"] = str(df["player.username"].nunique())
    title_filters["Total Replays"] = str(df["session_id"].nunique())
    if country_filters:
        title_filters[f"Countr{'y' if len(country_filters) == 1 else 'ies'}"] = (
            ", ".join(country.value for country in country_filters)
        )
    return create_tier_frequency_heatmap(
        df,
        title_filters=title_filters,
        min_appearances=min_appearances,
    )
