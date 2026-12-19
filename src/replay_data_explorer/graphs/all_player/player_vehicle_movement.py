import bisect
import math
from collections import OrderedDict
from functools import wraps
from typing import Callable, ParamSpec

import plotly.graph_objects as go
from plotly.colors import qualitative

from src.common.factories import ServiceFactory
from src.replay_data_explorer.common import get_graph_width, hex_to_rgba
from src.replay_data_explorer.configuration.graph_configuration import (
    BATTLE_RATING_TIER_COLORS,
)
from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.graphs.initialization import (
    ensure_visible_plot_title,
)
from src.replay_data_explorer.services.title_builder import TitleBuilder
from src.replay_data_grabber.models import Player, Replay

_TEAM_SPAWN_COLORS = {
    1: BATTLE_RATING_TIER_COLORS[BattleRatingTier.BALANCED]["hex"],
    2: BATTLE_RATING_TIER_COLORS[BattleRatingTier.PARTIAL_UPTIER]["hex"],
}
_TEAM_SPAWN_STYLES = {
    team: {"line": color, "fill": hex_to_rgba(color, 0.12)} for team, color in _TEAM_SPAWN_COLORS.items()
}
_HEADING_MARKER_INTERVAL_MS = 1000
_HEADING_TRAVEL_LOOKAHEAD_MS = 500
_HEADING_MAX_TRAVEL_INTERVAL_MS = 1500
_HEADING_MIN_TRAVEL_SPEED_MPS = 1.0
_HEADING_ALIGNMENT_TOLERANCE_DEGREES = 1.0
_SPEED_LOOKBACK_MS = 500
_SPEED_MAX_LOOKBACK_INTERVAL_MS = 1500
_KILL_POSITION_TOLERANCE_MS = 500
_PLOT_BOUNDS_PADDING_FRACTION = 0.08

P = ParamSpec("P")


def _add_data_accuracy_note(
    graph_factory: Callable[P, go.Figure | None],
) -> Callable[P, go.Figure | None]:
    @wraps(graph_factory)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> go.Figure | None:
        figure = graph_factory(*args, **kwargs)
        if figure is not None:
            figure.add_annotation(
                x=0.5,
                y=-0.2,
                xref="paper",
                yref="paper",
                text=(
                    "Data accuracy: Players farther from the replay author may have "
                    "less accurate position and orientation data."
                ),
                showarrow=False,
                xanchor="center",
                yanchor="top",
                font={"size": 11, "color": "gray"},
                align="center",
            )
        return figure

    return wrapper


def _interpolate_position_at_time(player: Player, vehicle_name: str, time_ms: int) -> tuple[float, float] | None:
    candidates = []
    for track in player.movement.tracks:
        if track.entity_name != vehicle_name:
            continue

        samples = track.samples
        times = samples.t_ms
        index = bisect.bisect_left(times, time_ms)
        if index < len(times) and times[index] == time_ms:
            candidates.append((samples.position.x_m[index], samples.position.z_m[index]))
        elif index == 0:
            if times and times[0] - time_ms <= _KILL_POSITION_TOLERANCE_MS:
                candidates.append((samples.position.x_m[0], samples.position.z_m[0]))
        elif index == len(times):
            if time_ms - times[-1] <= _KILL_POSITION_TOLERANCE_MS:
                candidates.append((samples.position.x_m[-1], samples.position.z_m[-1]))
        else:
            before_time = times[index - 1]
            after_time = times[index]
            interval_ms = after_time - before_time
            if interval_ms <= 0:
                continue
            ratio = (time_ms - before_time) / interval_ms
            candidates.append(
                (
                    samples.position.x_m[index - 1]
                    + ratio * (samples.position.x_m[index] - samples.position.x_m[index - 1]),
                    samples.position.z_m[index - 1]
                    + ratio * (samples.position.z_m[index] - samples.position.z_m[index - 1]),
                )
            )

    return candidates[0] if len(candidates) == 1 else None


@_add_data_accuracy_note
@ensure_visible_plot_title
def create_player_vehicle_movement_figure(replay: Replay) -> go.Figure:
    """Plot each player's map-space movement tracks and sparse heading markers."""
    tracks_by_player = [
        (player, track) for player in replay.players for track in player.movement.tracks if track.samples.t_ms
    ]
    if not tracks_by_player:
        raise ValueError("Replay contains no player movement samples.")

    service_factory = ServiceFactory()
    vehicle_catalog = service_factory.get_vehicle_service().get_all_vehicles(search_datetime=replay.start_time)
    vehicle_display_names = {internal_name: vehicle.name for internal_name, vehicle in vehicle_catalog.items()}
    vehicle_country_names = {internal_name: vehicle.country.value for internal_name, vehicle in vehicle_catalog.items()}
    map_key = (replay.level or "").casefold()
    map_metadata = (
        service_factory.get_map_service().get_map_metadata(
            map_key,
            replay.level_settings,
            search_datetime=replay.start_time,
        )
        if map_key
        else None
    )
    mission_battle_areas = (
        map_metadata.mission_battle_areas if map_metadata is not None else ()
    )
    spawn_zone_groups = (
        list(map_metadata.spawn_zones.items()) if map_metadata is not None else []
    )

    player_slots = sorted(
        {player.slot if player.slot is not None else player.username for player, _ in tracks_by_player},
        key=str,
    )
    player_names = {}
    for player, _ in tracks_by_player:
        player_key = player.slot if player.slot is not None else player.username
        player_names[player_key] = player.display_name or f"Player {player_key}"
    palette = list(qualitative.Dark24)
    if len(player_slots) > len(palette):
        palette = [f"hsl({(index * 137.508) % 360:.3f}, 80%, 38%)" for index in range(len(player_slots))]
    player_colors = dict(zip(player_slots, palette))
    figure = go.Figure()
    displayed_player_groups = set()
    displayed_legend_groups = set()
    trace_player_keys = []

    def add_trace(trace, player_key=None):
        figure.add_trace(trace)
        trace_player_keys.append(player_key)

    for player, track in tracks_by_player:
        player_key = player.slot if player.slot is not None else player.username
        player_label = player.display_name or f"Player {player_key}"
        color = player_colors[player_key]
        samples = track.samples
        times = samples.t_ms
        x_positions = samples.position.x_m
        elevations = samples.position.y_m
        z_positions = samples.position.z_m
        yaw_values = (
            samples.orientation.yaw_deg
            if samples.orientation is not None and samples.orientation.yaw_deg is not None
            else [None] * len(times)
        )
        tank_name = vehicle_display_names.get(track.entity_name, track.entity_name)
        country_name = vehicle_country_names.get(track.entity_name, "Unavailable")
        hover_data = []
        for sample_index, time_ms in enumerate(times):
            previous_index = (
                bisect.bisect_right(
                    times,
                    time_ms - _SPEED_LOOKBACK_MS,
                    hi=sample_index,
                )
                - 1
            )
            speed_display = "Unavailable"
            if previous_index >= 0:
                interval_ms = time_ms - times[previous_index]
                if 0 < interval_ms <= _SPEED_MAX_LOOKBACK_INTERVAL_MS:
                    distance = math.hypot(
                        x_positions[sample_index] - x_positions[previous_index],
                        z_positions[sample_index] - z_positions[previous_index],
                    )
                    speed_kmh = distance / (interval_ms / 1000) * 3.6
                    speed_display = f"{speed_kmh:.1f} km/h"
            yaw = yaw_values[sample_index]
            yaw_display = f"{yaw:.1f}°" if yaw is not None else "Unavailable"
            hover_data.append([time_ms / 1000, speed_display, elevations[sample_index], yaw_display])

        legend_key = (player_key, track.entity_name)
        show_legend = legend_key not in displayed_legend_groups
        displayed_legend_groups.add(legend_key)
        group_title = {"text": player_label} if player_key not in displayed_player_groups else None
        displayed_player_groups.add(player_key)
        add_trace(
            go.Scatter(
                x=x_positions,
                y=z_positions,
                mode="lines",
                name=tank_name,
                line={"width": 4, "color": color},
                legendgroup=str(player_key),
                legendgrouptitle=group_title,
                showlegend=show_legend,
                meta=[player_label, tank_name, country_name],
                customdata=hover_data,
                hovertemplate=(
                    "<b>Player Name:</b> %{meta[0]}<br>"
                    "<b>Tank Name:</b> %{meta[1]}<br>"
                    "<b>Country:</b> %{meta[2]}<br>"
                    "<b>Replay Time:</b> %{customdata[0]:.1f} s<br>"
                    "<b>Position (X, Z, Elevation):</b> "
                    "(%{x:.2f}, %{y:.2f}, %{customdata[2]:.2f}) m<br>"
                    "<b>Speed:</b> %{customdata[1]}<br>"
                    "<b>Hull Angle:</b> %{customdata[3]}<extra></extra>"
                ),
            ),
            player_key,
        )

        heading_samples = []
        last_heading_time_ms = None
        for sample_index, (time_ms, yaw) in enumerate(zip(times, yaw_values)):
            if yaw is None:
                continue
            if last_heading_time_ms is not None and time_ms - last_heading_time_ms < _HEADING_MARKER_INTERVAL_MS:
                continue
            last_heading_time_ms = time_ms
            travel_index = bisect.bisect_left(
                times,
                time_ms + _HEADING_TRAVEL_LOOKAHEAD_MS,
                lo=sample_index + 1,
            )
            if travel_index >= len(times):
                continue
            travel_interval_ms = times[travel_index] - time_ms
            if not 0 < travel_interval_ms <= _HEADING_MAX_TRAVEL_INTERVAL_MS:
                continue
            delta_x = x_positions[travel_index] - x_positions[sample_index]
            delta_z = z_positions[travel_index] - z_positions[sample_index]
            distance = math.hypot(delta_x, delta_z)
            if distance / (travel_interval_ms / 1000) < _HEADING_MIN_TRAVEL_SPEED_MPS:
                continue
            travel_bearing = math.degrees(math.atan2(delta_x, delta_z)) % 360
            heading_difference = abs((yaw - travel_bearing + 180) % 360 - 180)
            if heading_difference > _HEADING_ALIGNMENT_TOLERANCE_DEGREES:
                heading_samples.append((sample_index, yaw))

        if heading_samples:
            add_trace(
                go.Scatter(
                    x=[x_positions[index] for index, _ in heading_samples],
                    y=[z_positions[index] for index, _ in heading_samples],
                    mode="markers",
                    name="Hull heading",
                    legendgroup=str(player_key),
                    showlegend=False,
                    hoverinfo="skip",
                    marker={
                        "symbol": "triangle-up",
                        "size": 9,
                        "angle": [yaw for _, yaw in heading_samples],
                        "angleref": "up",
                        "color": color,
                        "line": {"color": "white", "width": 1},
                    },
                ),
                player_key,
            )

    player_by_key = {
        player.slot if player.slot is not None else player.username: player for player, _ in tracks_by_player
    }
    replay_players_by_slot = {player.slot: player for player in replay.players if player.slot is not None}
    if replay.author.slot is not None and replay.author.slot not in replay_players_by_slot:
        replay_players_by_slot[replay.author.slot] = replay.author

    kill_markers_by_player = {}
    seen_kill_events = set()
    if replay.start_time is not None:
        for event_owner in replay_players_by_slot.values():
            if event_owner.slot is None:
                continue
            for event in event_owner.kills.vehicles:
                if event.killer_slot != event_owner.slot or event.time_utc is None or not event.killer_vehicle:
                    continue
                event_time_ms = round((event.time_utc - replay.start_time).total_seconds() * 1000)
                if event_time_ms < 0:
                    continue
                event_key = (
                    event.killer_slot,
                    event.killer_vehicle,
                    event_time_ms,
                    event.victim_slot,
                    event.victim_username,
                    event.victim_vehicle,
                )
                if event_key in seen_kill_events:
                    continue
                seen_kill_events.add(event_key)

                killer_player = replay_players_by_slot.get(event.killer_slot)
                if killer_player is None:
                    continue
                position = _interpolate_position_at_time(
                    killer_player,
                    event.killer_vehicle,
                    event_time_ms,
                )
                if position is None:
                    continue
                player_key = killer_player.slot if killer_player.slot is not None else killer_player.username
                kill_markers_by_player.setdefault(player_key, []).append(
                    {
                        "x": position[0],
                        "z": position[1],
                        "player": player_names.get(player_key, killer_player.display_name),
                        "vehicle": event.killer_vehicle,
                        "victim": event.victim_username
                        or (f"Slot {event.victim_slot}" if event.victim_slot is not None else "Unknown"),
                        "victim_vehicle": event.victim_vehicle or "Unknown vehicle",
                        "time_ms": event_time_ms,
                    }
                )

    for player_key, markers in kill_markers_by_player.items():
        player = player_by_key.get(player_key)
        player_label = player_names.get(player_key, "Unknown player")
        player_team = player.team if player is not None else None
        add_trace(
            go.Scatter(
                x=[marker["x"] for marker in markers],
                y=[marker["z"] for marker in markers],
                mode="markers",
                name="Kills",
                legendgroup=str(player_key),
                showlegend=False,
                marker={
                    "symbol": "diamond",
                    "size": 12,
                    "color": _TEAM_SPAWN_COLORS.get(player_team, "#6b7280"),
                },
                customdata=[
                    [
                        player_label,
                        vehicle_display_names.get(marker["vehicle"], marker["vehicle"]),
                        marker["victim"],
                        vehicle_display_names.get(marker["victim_vehicle"], marker["victim_vehicle"]),
                        vehicle_country_names.get(marker["victim_vehicle"], "Unavailable"),
                        f"{marker['time_ms'] / 1000:.2f} s",
                    ]
                    for marker in markers
                ],
                hovertemplate=(
                    "<b>Kill Event</b><br>"
                    "Killer: %{customdata[0]}<br>"
                    "Killer Vehicle: %{customdata[1]}<br>"
                    "Victim: %{customdata[2]}<br>"
                    "Victim Vehicle: %{customdata[3]}<br>"
                    "Victim Country: %{customdata[4]}<br>"
                    "Replay Time: %{customdata[5]}<extra></extra>"
                ),
            ),
            player_key,
        )

    coordinate_unit = "m"
    plotted_x = [value for trace in figure.data for value in trace.x if value is not None]
    plotted_z = [value for trace in figure.data for value in trace.y if value is not None]
    x_extents = list(plotted_x)
    z_extents = list(plotted_z)
    for team, team_zone_groups in spawn_zone_groups:
        if team not in _TEAM_SPAWN_STYLES:
            continue
        for zones in team_zone_groups.values():
            for zone_x, zone_z, radius in zones:
                x_extents.extend((zone_x - radius, zone_x + radius))
                z_extents.extend((zone_z - radius, zone_z + radius))

    center_x = (min(x_extents) + max(x_extents)) / 2
    center_z = (min(z_extents) + max(z_extents)) / 2
    plot_span = max(
        max(x_extents) - min(x_extents),
        max(z_extents) - min(z_extents),
    )
    if plot_span == 0:
        plot_span = 1.0
    half_range = plot_span * (0.5 + _PLOT_BOUNDS_PADDING_FRACTION)
    figure.update_xaxes(
        title_text="World X (m)",
        range=[center_x - half_range, center_x + half_range],
    )
    figure.update_yaxes(
        title_text="World Z (m)",
        range=[center_z - half_range, center_z + half_range],
        scaleanchor="x",
        scaleratio=1,
    )
    if mission_battle_areas:
        mission_legend_name = "Mission boundary"
        mission_legend_group = "mission-boundary"
        mission_boundary_color = BATTLE_RATING_TIER_COLORS[
            BattleRatingTier.PARTIAL_UPTIER
        ]["hex"]
        for area_index, (
            area_x_min,
            area_x_max,
            area_z_min,
            area_z_max,
        ) in enumerate(mission_battle_areas):
            figure.add_shape(
                type="rect",
                x0=area_x_min,
                x1=area_x_max,
                y0=area_z_min,
                y1=area_z_max,
                line={"color": mission_boundary_color, "width": 2, "dash": "dash"},
                fillcolor="rgba(0,0,0,0)",
                layer="below",
                name=mission_legend_name,
                legendgroup=mission_legend_group,
                showlegend=area_index == 0,
            )
        add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines",
                name=mission_legend_name,
                legendgroup=mission_legend_group,
                showlegend=False,
                line={"color": mission_boundary_color, "width": 2, "dash": "dash"},
                hoverinfo="skip",
            )
        )

    for team, team_zone_groups in spawn_zone_groups:
        style = _TEAM_SPAWN_STYLES.get(team)
        if style is None:
            continue
        for spawn_index, zones in team_zone_groups.items():
            spawn_legend_group = f"spawn-team-{team}-group-{spawn_index}"
            spawn_legend_name = f"Team {team} spawn {spawn_index:02d} zones"
            for zone_index, (zone_x, zone_z, radius) in enumerate(zones):
                figure.add_shape(
                    type="circle",
                    x0=zone_x - radius,
                    x1=zone_x + radius,
                    y0=zone_z - radius,
                    y1=zone_z + radius,
                    line={"color": style["line"], "width": 1.5},
                    fillcolor=style["fill"],
                    layer="below",
                    name=spawn_legend_name,
                    legendgroup=spawn_legend_group,
                    showlegend=zone_index == 0,
                )
            add_trace(
                go.Scatter(
                    x=[zone[0] for zone in zones],
                    y=[zone[1] for zone in zones],
                    mode="markers",
                    name=spawn_legend_name,
                    legendgroup=spawn_legend_group,
                    showlegend=False,
                    marker={
                        "symbol": "circle-open",
                        "size": 8,
                        "color": style["line"],
                        "line": {"width": 2},
                    },
                    customdata=[[team, zone[2], index] for index, zone in enumerate(zones, start=1)],
                    hovertemplate=(
                        "<b>Spawn</b><br>"
                        "Team: %{customdata[0]}<br>"
                        "Position (X, Z): (%{x:.2f}, %{y:.2f}) "
                        f"{coordinate_unit}<br>"
                        "Radius: %{customdata[1]:.2f} m<br>"
                        "Zone: %{customdata[2]}<extra></extra>"
                    ),
                )
            )

    replay_label = replay.session_id or "Replay"

    def build_title(selected_player_keys: set[int | str], label: str) -> str:
        if len(selected_player_keys) == 1:
            player_filter = ("Player", player_names[next(iter(selected_player_keys))])
        else:
            player_filter = ("Players", label)
        return TitleBuilder.build_title(
            "Ground Vehicle Travel and Kills",
            filters=OrderedDict(
                [
                    player_filter,
                    ("Map", replay.level),
                    ("Replay", replay_label),
                ]
            ),
        )

    all_player_keys = set(player_slots)
    all_players_title = build_title(all_player_keys, "All players")
    author_team = replay.author.team
    author_team_keys = set()
    if author_team is not None:
        author_team_keys = {
            player.slot if player.slot is not None else player.username
            for player in replay.players
            if player.team == author_team
        } & all_player_keys
    if author_team_keys:
        for trace, player_key in zip(figure.data, trace_player_keys):
            if player_key is not None:
                trace.visible = player_key in author_team_keys
        default_title = build_title(author_team_keys, "Author's team")
    else:
        default_title = all_players_title
    figure.update_layout(
        title=default_title,
        width=get_graph_width(),
        height=700,
        margin={"r": 190, "b": 120},
        legend={
            "x": 1.02,
            "y": 0.94,
            "xanchor": "left",
            "yanchor": "top",
            "groupclick": "togglegroup",
        },
    )

    if author_team_keys:
        author_team_title = build_title(author_team_keys, "Author's team")
        figure.update_layout(
            updatemenus=[
                {
                    "type": "buttons",
                    "direction": "right",
                    "x": 1.02,
                    "y": 1.0,
                    "xanchor": "left",
                    "yanchor": "top",
                    "active": 1,
                    "buttons": [
                        {
                            "label": "All players",
                            "method": "update",
                            "args": [
                                {"visible": [True] * len(trace_player_keys)},
                                {"annotations[0].text": all_players_title},
                            ],
                        },
                        {
                            "label": "Author's team",
                            "method": "update",
                            "args": [
                                {
                                    "visible": [
                                        player_key is None or player_key in author_team_keys
                                        for player_key in trace_player_keys
                                    ]
                                },
                                {"annotations[0].text": author_team_title},
                            ],
                        },
                    ],
                }
            ]
        )
    return figure
