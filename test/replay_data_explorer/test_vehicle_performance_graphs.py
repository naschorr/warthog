from types import SimpleNamespace

import pandas as pd

from src.replay_data_explorer.graphs.all_player import vehicle_performance
from src.replay_data_explorer.graphs.initialization import (
    PLOTLY_COLOR_SCALE,
)
from src.replay_data_explorer.graphs.all_player.heatmap_premium_vehicle_kills_by_country_and_br import (
    create_heatmap_premium_vehicle_kills_by_country_and_br,
)
from src.replay_data_explorer.graphs.all_player.heatmap_queue_time_by_country_and_br import (
    create_heatmap_queue_time_by_country_and_br,
)


def make_performance_row(
    username: str,
    *,
    wait_time: float = 0,
    vehicle_kills: dict[str, int] | None = None,
    vehicle_deaths: dict[str, int] | None = None,
    country: str = "USA",
    battle_rating: float = 3.0,
) -> dict[str, object]:
    return {
        "battle_rating": battle_rating,
        "player.battle_rating": battle_rating,
        "player.country": country,
        "player.user_id": username,
        "player.username": username,
        "player.wait_time": wait_time,
        "player.vehicle_kills": vehicle_kills or {},
        "player.vehicle_deaths": vehicle_deaths or {},
    }


def make_vehicle(
    name: str,
    country: str,
    is_premium: bool = True,
    vehicle_type: str = "Medium Tank",
) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        country=country,
        is_premium=is_premium,
        vehicle_type=vehicle_type,
    )


def set_vehicle_metadata(monkeypatch) -> None:
    vehicles = {
        "premium_tank": make_vehicle("Premium Tank", "USA"),
        "premium_tank_b": make_vehicle("Premium Tank B", "Germany"),
        "p47m1re": make_vehicle("P-47M-1-RE", "USA", vehicle_type="Fighter"),
        "p47m1re_alt": make_vehicle("P-47M-1-RE", "USA", vehicle_type="Fighter"),
        "rare_premium": make_vehicle("Rare Premium", "USA"),
        "nine_player_premium": make_vehicle("Nine Player Premium", "USA"),
        "regular_tank": make_vehicle("Regular Tank", "USA", is_premium=False),
    }
    vehicles.update(
        {
            f"extra_premium_{index}": make_vehicle(f"ZZ Premium {index}", "USA")
            for index in range(8)
        }
    )
    monkeypatch.setattr(
        vehicle_performance.vehicle_service,
        "get_all_vehicles",
        lambda: vehicles,
    )


def test_queue_time_heatmap_averages_by_country_and_player_br() -> None:
    performance_df = pd.DataFrame(
        [
            make_performance_row(f"player-{index}", wait_time=1000 * (5 + index))
            for index in range(10)
        ]
    )

    figure = create_heatmap_queue_time_by_country_and_br(performance_df)

    assert figure is not None
    assert figure.data[0].z[0][0] == 9.5
    assert figure.data[0].x == ("3.0",)
    assert figure.data[0].y == ("USA",)
    assert "seconds" in figure.data[0].customdata[0][0]


def test_premium_vehicle_kill_heatmap_compares_vehicle_classes(monkeypatch) -> None:
    set_vehicle_metadata(monkeypatch)
    performance_df = pd.DataFrame(
        [
            make_performance_row(
                f"player-{index}",
                vehicle_kills={"premium_tank": 2, "regular_tank": 1},
            )
            for index in range(10)
        ]
    )

    figure = create_heatmap_premium_vehicle_kills_by_country_and_br(performance_df)

    assert figure is not None
    assert figure.data[0].z[0][0] == 1
    assert figure.data[0].colorscale == tuple(PLOTLY_COLOR_SCALE)
    assert figure.data[0].colorbar.title.text == "Kill Delta"
    assert {
        annotation.font.color
        for annotation in figure.layout.annotations
        if annotation.yref != "paper" or annotation.y <= 1
    } == {"white"}
    assert "Premium Mean Kills: 2.00" in figure.data[0].customdata[0][0]
    assert "Non-Premium Mean Kills: 1.00" in figure.data[0].customdata[0][0]


def test_unknown_vehicles_are_skipped_without_warning(monkeypatch, caplog) -> None:
    set_vehicle_metadata(monkeypatch)
    performance_df = pd.DataFrame(
        [
            make_performance_row(
                "player",
                vehicle_kills={"unlisted_vehicle": 1},
            )
        ]
    )

    observations = vehicle_performance.get_vehicle_performance_observations(
        performance_df
    )

    assert observations.empty
    assert "unknown vehicles" not in caplog.text
