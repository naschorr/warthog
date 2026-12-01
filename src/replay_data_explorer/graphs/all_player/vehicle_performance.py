import pandas as pd

from src.replay_data_explorer.graphs.initialization import (
    get_br_limited_graph_data,
    vehicle_service,
)


VEHICLE_OBSERVATION_COLUMNS = [
    "player_row_id",
    "player_identity",
    "country",
    "vehicle_type",
    "battle_rating",
    "vehicle_internal_name",
    "vehicle_name",
    "vehicle_country",
    "is_premium",
    "kills",
    "deaths",
]


def get_vehicle_performance_observations(performance_df: pd.DataFrame) -> pd.DataFrame:
    if performance_df.empty:
        return pd.DataFrame(columns=VEHICLE_OBSERVATION_COLUMNS)

    df, _ = get_br_limited_graph_data(
        performance_df,
        [
            "player.country",
            "player.user_id",
            "player.username",
            "player.battle_rating",
            "player.vehicle_kills",
            "player.vehicle_deaths",
        ],
        battle_rating_column="player.battle_rating",
    )
    vehicle_metadata = vehicle_service.get_all_vehicles()
    observations = []

    for player_row_id, (_, row) in enumerate(df.reset_index(drop=True).iterrows()):
        player_user_id = row["player.user_id"]
        player_username = row["player.username"]
        if pd.notna(player_user_id) and str(player_user_id).strip():
            player_identity = f"user:{player_user_id}"
        elif pd.notna(player_username) and str(player_username).strip():
            player_identity = f"name:{player_username}"
        else:
            player_identity = f"row:{player_row_id}"

        kills = row["player.vehicle_kills"]
        deaths = row["player.vehicle_deaths"]
        kills = kills if isinstance(kills, dict) else {}
        deaths = deaths if isinstance(deaths, dict) else {}

        for vehicle_internal_name in sorted(set(kills) | set(deaths)):
            if not vehicle_internal_name:
                continue
            vehicle = vehicle_metadata.get(vehicle_internal_name)
            if vehicle is None:
                continue

            vehicle_country = getattr(vehicle.country, "value", vehicle.country)
            vehicle_type = getattr(vehicle.vehicle_type, "value", vehicle.vehicle_type)
            observations.append(
                {
                    "player_row_id": player_row_id,
                    "player_identity": player_identity,
                    "country": row["player.country"],
                    "vehicle_type": vehicle_type or "Unknown",
                    "battle_rating": float(row["player.battle_rating"]),
                    "vehicle_internal_name": vehicle_internal_name,
                    "vehicle_name": vehicle.name,
                    "vehicle_country": vehicle_country,
                    "is_premium": bool(vehicle.is_premium),
                    "kills": int(kills.get(vehicle_internal_name, 0) or 0),
                    "deaths": int(deaths.get(vehicle_internal_name, 0) or 0),
                }
            )

    return pd.DataFrame(observations, columns=VEHICLE_OBSERVATION_COLUMNS)
