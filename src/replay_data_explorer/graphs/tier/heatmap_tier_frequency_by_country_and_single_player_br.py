from src.replay_data_explorer.graphs.initialization import *
from src.replay_data_explorer.graphs.tier.tier_frequency_heatmap_shared import (
    create_tier_frequency_heatmap,
)


@ensure_visible_plot_title
def create_heatmap_tier_frequency_by_country_and_single_player_br(
    player_performance_df: pd.DataFrame,
    *,
    player_name: Optional[str] = None,
    country_filters: Optional[list[Country]] = None,
    min_appearances: int = 10,
):
    if player_performance_df.empty:
        print("No performance data available for plotting")
        return None

    if player_name:
        player_performance_df = player_performance_df[
            player_performance_df["player.username"] == player_name
        ]
        if player_performance_df.empty:
            print(f"No performance data available for player {player_name}")
            return None

    df, _ = get_player_br_limited_graph_data(
        player_performance_df,
        [
            "session_id",
            "player.username",
            "player.country",
            "player.tier_status",
        ],
        battle_rating_column="player.battle_rating",
        require_valid_br_delta=True,
    )
    if df.empty:
        print("No tier data available after BR filtering")
        return None

    df = df.drop(columns=["battle_rating"])
    df = df[df["player.battle_rating"].notna() & df["player.tier_status"].notna()]
    if country_filters:
        df = df[df["player.country"].isin([country.value for country in country_filters])]

    if df.empty:
        print("No tier data available after filtering")
        return None

    title_filters = OrderedDict()
    if player_name:
        title_filters["Player"] = player_name
    title_filters["Min Appearances"] = str(min_appearances)
    title_filters["Battles"] = str(len(df))
    title_filters["Total Replays"] = str(df["session_id"].nunique())
    if country_filters:
        title_filters[f"Countr{'y' if len(country_filters) == 1 else 'ies'}"] = (
            ", ".join(country.value for country in country_filters)
        )

    return create_tier_frequency_heatmap(
        df,
        title_filters=title_filters,
        min_appearances=min_appearances,
        count_label="Battles",
        player_name=player_name,
    )
