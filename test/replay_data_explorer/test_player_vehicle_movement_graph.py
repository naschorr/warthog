from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.common.services.map_service import MapMetadata
import src.replay_data_explorer.graphs.all_player.player_vehicle_movement as movement_graph
from src.replay_data_grabber.models import (
    KillDetail,
    Kills,
    MovementOrientationSamples,
    MovementPositionSamples,
    MovementSamples,
    MovementTrack,
    Player,
    PlayerMovement,
    Replay,
)


def _make_replay(
    yaw_degrees: float,
    *,
    username: str = "Ranol",
    slot: int = 0,
    team: int = 1,
) -> Replay:
    track = MovementTrack(
        entity_type="ground_vehicle",
        entity_name="test_tank",
        life_index=1,
        samples=MovementSamples(
            t_ms=[0, 500, 1000],
            position=MovementPositionSamples(
                x_m=[0.0, 0.0, 0.0],
                y_m=[0.0, 1.0, 2.0],
                z_m=[0.0, 5.0, 10.0],
            ),
            orientation=MovementOrientationSamples(
                yaw_deg=[yaw_degrees, yaw_degrees, yaw_degrees]
            ),
        ),
    )
    player = Player(
        username=username,
        slot=slot,
        team=team,
        movement=PlayerMovement(tracks=[track]),
    )
    return Replay(
        session_id="test-replay",
        author=player,
        players=[player],
    )


def _mock_vehicle_service(monkeypatch) -> None:
    vehicle = SimpleNamespace(
        name="Test Tank",
        country=SimpleNamespace(value="France"),
    )
    service_factory = Mock()
    service_factory.return_value.get_vehicle_service.return_value.get_all_vehicles.return_value = {
        "test_tank": vehicle
    }
    service_factory.return_value.get_map_service.return_value.get_map_metadata.return_value = MapMetadata()
    monkeypatch.setattr(movement_graph, "ServiceFactory", service_factory)


def test_player_vehicle_movement_figure_shows_tracks_and_sparse_heading(
    monkeypatch,
):
    _mock_vehicle_service(monkeypatch)

    figure = movement_graph.create_player_vehicle_movement_figure(_make_replay(90.0))

    movement_trace, heading_trace = figure.data
    assert movement_trace.name == "Test Tank"
    assert movement_trace.legendgrouptitle.text == "Ranol"
    assert list(movement_trace.meta) == ["Ranol", "Test Tank", "France"]
    assert movement_trace.customdata[1][1] == "36.0 km/h"
    assert "Position (X, Z, Elevation)" in movement_trace.hovertemplate
    assert heading_trace.hoverinfo == "skip"
    assert list(heading_trace.marker.angle) == [90.0]
    assert figure.layout.yaxis.scaleanchor == "x"
    assert figure.layout.title.text == ""
    assert "Replay: test-replay" in figure.layout.annotations[0].text
    assert "example.wrpl" not in figure.layout.annotations[0].text
    assert "Hull angle" not in figure.layout.annotations[0].text
    accuracy_note = next(
        annotation
        for annotation in figure.layout.annotations
        if "Data accuracy:" in annotation.text
    )
    assert "farther from the replay author" in accuracy_note.text
    assert accuracy_note.xref == "paper"
    assert accuracy_note.yref == "paper"
    assert accuracy_note.y < 0
    assert figure.layout.margin.b >= 120
    assert [button.label for button in figure.layout.updatemenus[0].buttons] == [
        "All players",
        "Author's team",
    ]
    assert figure.layout.updatemenus[0].y == 1.0
    assert figure.layout.updatemenus[0].yanchor == "top"
    assert figure.layout.legend.y == 0.94


@pytest.mark.parametrize(
    ("yaw_degrees", "has_heading_markers"),
    [(1.0, False), (1.1, True)],
)
def test_heading_markers_require_more_than_one_degree_from_travel(
    monkeypatch,
    yaw_degrees,
    has_heading_markers,
):
    _mock_vehicle_service(monkeypatch)

    figure = movement_graph.create_player_vehicle_movement_figure(
        _make_replay(yaw_degrees)
    )

    assert len(figure.data) == (2 if has_heading_markers else 1)


def test_author_team_button_filters_players_but_keeps_map_layers(monkeypatch):
    _mock_vehicle_service(monkeypatch)
    replay = _make_replay(90.0)
    opposing_player = _make_replay(
        90.0,
        username="Opponent",
        slot=1,
        team=2,
    ).players[0]
    replay.players.append(opposing_player)
    replay.level = "avg_normandy"
    movement_graph.ServiceFactory.return_value.get_map_service.return_value.get_map_metadata.return_value = (
        MapMetadata(
            map_bounds=(0.0, 4096.0, 0.0, 4096.0),
            spawn_zones={1: {1: ((100.0, 200.0, 10.0),)}},
        )
    )

    figure = movement_graph.create_player_vehicle_movement_figure(replay)

    menu = figure.layout.updatemenus[0]
    assert [button.label for button in menu.buttons] == [
        "All players",
        "Author's team",
    ]
    author_team_visibility = list(menu.buttons[1].args[0]["visible"])
    assert len(author_team_visibility) == len(figure.data)
    assert author_team_visibility[:4] == [True, True, False, False]
    assert any(author_team_visibility[4:])
    assert menu.active == 1
    assert [trace.visible for trace in figure.data[:4]] == [
        True,
        True,
        False,
        False,
    ]


def test_graph_includes_team_colored_kills_and_map_spawn_zones(monkeypatch):
    _mock_vehicle_service(monkeypatch)
    replay = _make_replay(90.0)
    replay.level = "avg_normandy"
    replay.level_settings = (
        "gamedata/missions/cta/tanks/normandy/normandy_conq2.blk"
    )
    replay.start_time = datetime(2026, 12, 16, 12, 0, 0)
    replay.players[0].kills = Kills(
        vehicles=[
            KillDetail(
                killer_vehicle="test_tank",
                killer_slot=0,
                victim_vehicle="enemy_tank",
                victim_username="Enemy",
                victim_slot=1,
                time_utc=replay.start_time + timedelta(milliseconds=500),
            )
        ]
    )
    movement_graph.ServiceFactory.return_value.get_map_service.return_value.get_map_metadata.return_value = (
        MapMetadata(
            map_bounds=(0.0, 4096.0, 0.0, 4096.0),
            mission_battle_areas=((885.0, 3685.0, 1980.0, 4780.0),),
            spawn_zones={1: {1: ((100.0, 200.0, 10.0),)}},
        )
    )

    figure = movement_graph.create_player_vehicle_movement_figure(replay)

    kill_trace = next(trace for trace in figure.data if trace.name == "Kills")
    assert list(kill_trace.x) == [0.0]
    assert list(kill_trace.y) == [5.0]
    assert kill_trace.marker.symbol == "diamond"
    assert kill_trace.marker.color == movement_graph._TEAM_SPAWN_COLORS[1]
    assert tuple(kill_trace.customdata[0][2:4]) == ("Enemy", "enemy_tank")
    assert "Victim Country" in kill_trace.hovertemplate

    mission_trace = next(
        trace for trace in figure.data if trace.name == "Mission boundary"
    )
    assert mission_trace.showlegend is False
    assert mission_trace.line.color == movement_graph.BATTLE_RATING_TIER_COLORS[
        movement_graph.BattleRatingTier.PARTIAL_UPTIER
    ]["hex"]
    spawn_trace = next(
        trace for trace in figure.data if "spawn" in trace.name.casefold()
    )
    assert "Team:" in spawn_trace.hovertemplate
    assert "Radius:" in spawn_trace.hovertemplate
    assert "Zone:" in spawn_trace.hovertemplate
    assert any(shape.type == "circle" for shape in figure.layout.shapes)
    assert any(shape.type == "rect" for shape in figure.layout.shapes)
    assert "Datamined terrain bounds" not in [trace.name for trace in figure.data]
    assert "Mission battle area" not in [trace.name for trace in figure.data]
    mission_bounds = next(
        shape
        for shape in figure.layout.shapes
        if shape.type == "rect" and shape.x0 == 885.0
    )
    assert mission_bounds.name == "Mission boundary"
    assert mission_bounds.showlegend is True
    assert mission_bounds.legendgroup == "mission-boundary"
    assert mission_bounds.line.color == movement_graph.BATTLE_RATING_TIER_COLORS[
        movement_graph.BattleRatingTier.PARTIAL_UPTIER
    ]["hex"]
    assert (mission_bounds.x0, mission_bounds.x1) == (885.0, 3685.0)
    assert (mission_bounds.y0, mission_bounds.y1) == (1980.0, 4780.0)
    assert not any(
        shape.type == "rect" and shape.x0 == 0.0
        for shape in figure.layout.shapes
    )
    assert figure.layout.xaxis.range == pytest.approx((-66.8, 176.8))
    assert figure.layout.yaxis.range == pytest.approx((-16.8, 226.8))
    assert "Map: avg_normandy" in figure.layout.annotations[0].text
    assert "Replay: test-replay" in figure.layout.annotations[0].text
    assert "Hull angle" not in figure.layout.annotations[0].text


def test_spawn_zone_legend_hides_markers_and_all_zone_shapes(monkeypatch):
    _mock_vehicle_service(monkeypatch)
    replay = _make_replay(90.0)
    replay.level = "avg_normandy"
    movement_graph.ServiceFactory.return_value.get_map_service.return_value.get_map_metadata.return_value = (
        MapMetadata(
            spawn_zones={
                1: {
                    1: (
                        (100.0, 200.0, 10.0),
                        (150.0, 250.0, 10.0),
                    )
                }
            }
        )
    )

    figure = movement_graph.create_player_vehicle_movement_figure(replay)
    spawn_trace = next(
        trace for trace in figure.data if "spawn" in trace.name.casefold()
    )
    spawn_shapes = [
        shape for shape in figure.layout.shapes if shape.type == "circle"
    ]

    assert spawn_trace.showlegend is False
    assert len(spawn_shapes) == 2
    assert [shape.showlegend for shape in spawn_shapes] == [True, False]
    assert all(
        shape.legendgroup == spawn_trace.legendgroup for shape in spawn_shapes
    )
    assert figure.layout.legend.groupclick == "togglegroup"
