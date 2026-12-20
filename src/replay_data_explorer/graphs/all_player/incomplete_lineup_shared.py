import pandas as pd

from src.replay_data_explorer.graphs.initialization import get_br_limited_graph_data


def prepare_incomplete_lineup_data(
    performance_df: pd.DataFrame,
    *,
    max_lineup_size: int,
    additional_columns: tuple[str, ...] = (),
    country_filters=None,
) -> pd.DataFrame:
    columns = [
        "session_id",
        "player.country",
        "player.username",
        "player.lineup",
        *additional_columns,
    ]
    df, _ = get_br_limited_graph_data(
        performance_df,
        columns,
        battle_rating_column="player.battle_rating",
    )
    df["player.battle_rating"] = pd.to_numeric(
        df["player.battle_rating"], errors="raise"
    )
    df = df.loc[df["player.battle_rating"] > 0]

    valid_lineups = df["player.lineup"].map(
        lambda lineup: (
            isinstance(lineup, list)
            and bool(lineup)
            and all(
                isinstance(vehicle, str) and bool(vehicle.strip())
                for vehicle in lineup
            )
        )
    )
    df = df.loc[valid_lineups].copy()
    if country_filters:
        country_values = [country.value for country in country_filters]
        df = df.loc[df["player.country"].isin(country_values)].copy()

    df["_incomplete_lineup"] = df["player.lineup"].map(
        lambda lineup: len(lineup) <= max_lineup_size
    )
    return df
