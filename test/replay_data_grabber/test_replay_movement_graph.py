import argparse
import bisect
from collections import OrderedDict
from datetime import datetime, timedelta
import math
from pathlib import Path
import re
from typing import Any, Sequence

import plotly.graph_objects as go
import pytest
from plotly.colors import qualitative

from src.common.factories import ServiceFactory
from src.replay_data_explorer.common import get_graph_width, hex_to_rgba
from src.replay_data_explorer.configuration.graph_configuration import (
    BATTLE_RATING_TIER_COLORS,
)
from src.replay_data_explorer.enums import BattleRatingTier
from src.replay_data_explorer.graphs.initialization import ensure_visible_plot_title
from src.replay_data_explorer.services.title_builder import TitleBuilder
from src.replay_data_grabber.models import Player
from src.replay_data_grabber.services.replay_movement_decoder_service import (
    extract_movement_data,
)


# Datamine tank-map bounds and mission battle-area bounds, in map meters.
_DATAMINE_MAP_BOUNDS = {
    "avg_iberian_castle": (0.0, 4096.0, 0.0, 4096.0),
    "avg_normandy": (0.0, 4096.0, 0.0, 4096.0),
    "avg_vlaanderen": (0.0, 2048.0, 0.0, 2048.0),
}
_DATAMINE_MISSION_BATTLE_AREAS = {
    ("avg_iberian_castle", "iberian_castle_dom"): (
        250.0,
        3450.0,
        250.0,
        3450.0,
    ),
    ("avg_normandy", "normandy_conq2"): (
        885.0,
        3685.0,
        1980.0,
        4780.0,
    ),
}
DATAMINE_SPAWN_TEAM_BY_PLAYER_TEAM = {"avg_vlaanderen": {1: 2, 2: 1}}
DATAMINE_SPAWN_ZONES = {
    "avg_vlaanderen": {
        1: {
            1: ((1501.11, 191.699, 6.0064),),
            2: ((439.0, 148.3, 4.5864),),
        },
        2: {
            1: ((449.359, 1816.97, 3.6526),),
            2: ((1504.55, 1777.0, 0.8135),),
        },
    },
    "avg_normandy": {
        2: {
            1: ((1679.97, 3444.97, 9.9938),),
            2: ((1695.51, 3120.81, 10.0),),
        },
    },
}
_TEAM_SPAWN_COLORS = {
    1: BATTLE_RATING_TIER_COLORS[BattleRatingTier.BALANCED]["hex"],
    2: BATTLE_RATING_TIER_COLORS[BattleRatingTier.PARTIAL_UPTIER]["hex"],
}
_TEAM_SPAWN_STYLES = {
    team: {"line": color, "fill": hex_to_rgba(color, 0.12)}
    for team, color in _TEAM_SPAWN_COLORS.items()
}
_KILL_POSITION_TOLERANCE_MS = 500
_HULL_HEADING_MARKER_INTERVAL_MS = 1000
_HULL_HEADING_TRAVEL_LOOKAHEAD_MS = 500
_HULL_HEADING_MAX_TRAVEL_INTERVAL_MS = 1500
_HULL_HEADING_MIN_TRAVEL_SPEED_MPS = 1.0
_HULL_HEADING_ALIGNMENT_TOLERANCE_DEGREES = 1.0
_SPEED_LOOKBACK_MS = 500
_SPEED_MAX_LOOKBACK_INTERVAL_MS = 1500


def _interpolate_position_at_time(
    samples: Sequence[dict[str, Any]], time_ms: int
) -> tuple[float, float] | None:
    sample_times = [sample["time_ms"] for sample in samples]
    index = bisect.bisect_left(sample_times, time_ms)
    if index < len(samples) and sample_times[index] == time_ms:
        position = samples[index]["position"]
        return position["x"], position["z"]
    if index == 0:
        if sample_times[0] - time_ms > _KILL_POSITION_TOLERANCE_MS:
            return None
        position = samples[0]["position"]
        return position["x"], position["z"]
    if index == len(samples):
        if time_ms - sample_times[-1] > _KILL_POSITION_TOLERANCE_MS:
            return None
        position = samples[-1]["position"]
        return position["x"], position["z"]
    if len(samples) == 1:
        return None

    before = samples[index - 1]
    after = samples[index]
    elapsed = after["time_ms"] - before["time_ms"]
    if elapsed <= 0:
        return None
    ratio = (time_ms - before["time_ms"]) / elapsed
    return (
        before["position"]["x"]
        + ratio * (after["position"]["x"] - before["position"]["x"]),
        before["position"]["z"]
        + ratio * (after["position"]["z"] - before["position"]["z"]),
    )


def _player_kill_events(
    player: Player, replay_start_time: datetime | None
) -> list[dict[str, Any]]:
    if player.slot is None or replay_start_time is None:
        return []

    events = []
    for detail in player.kills.vehicles:
        if detail.killer_slot != player.slot or detail.time_utc is None:
            continue
        time_ms = round(
            (detail.time_utc - replay_start_time).total_seconds() * 1000
        )
        if time_ms < 0:
            continue
        events.append(
            {
                "killer_slot": detail.killer_slot,
                "killer_vehicle": detail.killer_vehicle,
                "victim_slot": detail.victim_slot,
                "victim_username": detail.victim_username,
                "victim_vehicle": detail.victim_vehicle,
                "time_ms": time_ms,
            }
        )
    return events


@ensure_visible_plot_title
def create_player_travel_figure(
    movement_result: dict[str, Any],
    player_name: str | None,
    *,
    vehicle_display_names: dict[str, str] | None = None,
    vehicle_country_names: dict[str, str] | None = None,
    author_team_slots: set[int] | None = None,
    player_teams: dict[int, int] | None = None,
    map_name: str | None = None,
    replay_name: str | None = None,
    level_settings: str | None = None,
    player_team: int | None = None,
) -> go.Figure:
    ground_sync = movement_result["ground_sync"]
    tracks = ground_sync["tracks"]
    identity_windows = ground_sync["identity_windows"]
    map_key = (map_name or "").casefold()
    map_bounds = _DATAMINE_MAP_BOUNDS.get(map_key)
    mission_key = (
        Path(level_settings.replace("\\", "/")).stem.casefold()
        if level_settings
        else ""
    )
    battle_area_bounds = _DATAMINE_MISSION_BATTLE_AREAS.get(
        (map_key, mission_key)
    )
    spawn_team = DATAMINE_SPAWN_TEAM_BY_PLAYER_TEAM.get(map_key, {}).get(
        player_team, player_team
    )
    spawn_zone_groups_by_team = (
        list(DATAMINE_SPAWN_ZONES.get(map_key, {}).items())
        if player_name is None
        else (
            [(spawn_team, DATAMINE_SPAWN_ZONES.get(map_key, {}).get(spawn_team, {}))]
            if DATAMINE_SPAWN_ZONES.get(map_key, {}).get(spawn_team)
            else []
        )
    )
    coordinate_unit = "m" if map_bounds is not None else None
    selected_windows = [
        window
        for windows in identity_windows.values()
        for window in windows
        if player_name is None
        or (window.get("player_name") or "").casefold() == player_name.casefold()
    ]
    if player_name is None:
        if vehicle_display_names is None:
            raise ValueError(
                "Vehicle display names are required for an all-player graph."
            )
        missing_display_names = sorted(
            {window["vehicle"] for window in selected_windows}
            - vehicle_display_names.keys()
        )
        if missing_display_names:
            raise ValueError(
                "Missing vehicle display names for all-player graph: "
                + ", ".join(missing_display_names)
            )
        player_slots = sorted(
            {window["player_slot"] for window in selected_windows}
        )
        player_palette = list(qualitative.Dark24)
        if len(player_slots) > len(player_palette):
            player_palette = [
                f"hsl({(index * 137.508) % 360:.3f}, 80%, 38%)"
                for index in range(len(player_slots))
            ]
        player_colors = dict(zip(player_slots, player_palette))
        vehicle_colors = {}
    else:
        player_vehicle_names = sorted(
            {window["vehicle"] for window in selected_windows}
        )
        vehicle_palette = list(qualitative.Dark24)
        if len(player_vehicle_names) > len(vehicle_palette):
            vehicle_palette = [
                f"hsl({(index * 137.508) % 360:.3f}, 80%, 38%)"
                for index in range(len(player_vehicle_names))
            ]
        vehicle_colors = dict(zip(player_vehicle_names, vehicle_palette))
        player_colors = {}
    figure = go.Figure()
    trace_count = 0
    displayed_legend_groups: set[tuple[int, str]] = set()
    displayed_player_groups: set[int] = set()
    kill_marker_candidates: dict[
        tuple[Any, ...], dict[tuple[int, int], dict[str, Any]]
    ] = {}
    kill_events = movement_result.get("kill_events", [])

    for uid_text, windows in identity_windows.items():
        uid = int(uid_text)
        track = tracks.get(uid, [])
        player_windows = [
            window
            for window in windows
            if player_name is None
            or (window.get("player_name") or "").casefold() == player_name.casefold()
        ]
        for window_index, window in enumerate(player_windows, start=1):
            samples = sorted(
                (
                    sample
                    for sample in track
                    if window["start_ms"] <= sample["time_ms"] <= window["end_ms"]
                    and (
                        player_name is None
                        or (
                            sample.get("identity", {}).get("player_name") or ""
                        ).casefold()
                        == player_name.casefold()
                    )
                    and sample.get("identity", {}).get("player_slot")
                    == window["player_slot"]
                    and sample.get("identity", {}).get("vehicle")
                    == window["vehicle"]
                    and sample.get("identity", {}).get("entity_id")
                    == window["entity_id"]
                ),
                key=lambda sample: sample["time_ms"],
            )
            if not samples:
                continue

            vehicle = window["vehicle"]
            vehicle_color = (
                player_colors[window["player_slot"]]
                if player_name is None
                else vehicle_colors[vehicle]
            )
            player_label = window.get("player_name") or (
                f"Slot {window['player_slot']}"
            )
            mapping_confidence = window.get("mapping_confidence", "inferred")
            mapping_basis = window.get("mapping_basis")
            mapping_label = (
                f"{mapping_confidence}, {mapping_basis}"
                if mapping_basis
                else mapping_confidence
            )
            if player_name is None:
                display_name = vehicle_display_names[vehicle]
                player_slot = window["player_slot"]
                legend_group = f"player-{player_slot}"
                legend_key = (window["player_slot"], vehicle)
                show_legend = legend_key not in displayed_legend_groups
                displayed_legend_groups.add(legend_key)
                legend_group_title = (
                    {"text": player_label}
                    if player_slot not in displayed_player_groups
                    else None
                )
                displayed_player_groups.add(player_slot)
                trace_name = display_name
            else:
                legend_group = None
                legend_group_title = None
                show_legend = True
                trace_name = (
                    f"{vehicle} - UID {uid} - window {window_index} "
                    f"({mapping_label})"
                )
            tank_name = (vehicle_display_names or {}).get(vehicle, vehicle)
            country_name = (vehicle_country_names or {}).get(
                vehicle, "Unavailable"
            )
            sample_times = [sample["time_ms"] for sample in samples]
            line_customdata = []
            for sample_index, sample in enumerate(samples):
                previous_sample_index = bisect.bisect_right(
                    sample_times,
                    sample["time_ms"] - _SPEED_LOOKBACK_MS,
                    hi=sample_index,
                ) - 1
                speed_display = "Unavailable"
                if previous_sample_index >= 0:
                    previous_sample = samples[previous_sample_index]
                    interval_ms = sample["time_ms"] - previous_sample["time_ms"]
                    if 0 < interval_ms <= _SPEED_MAX_LOOKBACK_INTERVAL_MS:
                        distance = math.hypot(
                            sample["position"]["x"]
                            - previous_sample["position"]["x"],
                            sample["position"]["z"]
                            - previous_sample["position"]["z"],
                        )
                        speed_kmh = distance / (interval_ms / 1000) * 3.6
                        speed_display = f"{speed_kmh:.1f} km/h"
                heading = sample.get("hull_heading_degrees")
                heading_display = (
                    f"{heading:.1f}°" if heading is not None else "Unavailable"
                )
                position_unit = coordinate_unit or "units unverified"
                position_display = (
                    f"({sample['position']['x']:.2f}, "
                    f"{sample['position']['z']:.2f}, "
                    f"{sample['position']['height']:.2f}) {position_unit}"
                )
                line_customdata.append(
                    [
                        player_label,
                        tank_name,
                        country_name,
                        f"{sample['time_ms'] / 1000:.1f} s",
                        position_display,
                        speed_display,
                        heading_display,
                    ]
                )
            figure.add_trace(
                go.Scatter(
                    x=[sample["position"]["x"] for sample in samples],
                    y=[sample["position"]["z"] for sample in samples],
                    mode="lines",
                    opacity=1,
                    name=trace_name,
                    line={"width": 4, "color": vehicle_color},
                    legendgroup=legend_group,
                    legendgrouptitle=legend_group_title,
                    showlegend=show_legend,
                    meta={"player_slot": window["player_slot"]},
                    customdata=line_customdata,
                    hovertemplate=(
                        "<b>Player Name:</b> %{customdata[0]}<br>"
                        "<b>Tank Name:</b> %{customdata[1]}<br>"
                        "<b>Country:</b> %{customdata[2]}<br>"
                        "<b>Replay Time:</b> %{customdata[3]}<br>"
                        "<b>Position (X, Z, Elevation):</b> %{customdata[4]}<br>"
                        "<b>Speed:</b> %{customdata[5]}<br>"
                        "<b>Hull Angle:</b> %{customdata[6]}"
                        "<extra></extra>"
                    ),
                )
            )
            trace_count += 1
            heading_samples = []
            last_heading_time_ms = None
            for sample_index, sample in enumerate(samples):
                heading = sample.get("hull_heading_degrees")
                if heading is None:
                    continue
                if (
                    last_heading_time_ms is not None
                    and sample["time_ms"] - last_heading_time_ms
                    < _HULL_HEADING_MARKER_INTERVAL_MS
                ):
                    continue
                last_heading_time_ms = sample["time_ms"]
                travel_sample_index = bisect.bisect_left(
                    sample_times,
                    sample["time_ms"] + _HULL_HEADING_TRAVEL_LOOKAHEAD_MS,
                    lo=sample_index + 1,
                )
                if travel_sample_index >= len(samples):
                    continue
                travel_sample = samples[travel_sample_index]
                travel_interval_ms = travel_sample["time_ms"] - sample["time_ms"]
                if travel_interval_ms > _HULL_HEADING_MAX_TRAVEL_INTERVAL_MS:
                    continue
                delta_x = (
                    travel_sample["position"]["x"] - sample["position"]["x"]
                )
                delta_z = (
                    travel_sample["position"]["z"] - sample["position"]["z"]
                )
                travel_distance = math.hypot(delta_x, delta_z)
                travel_speed = travel_distance / (travel_interval_ms / 1000)
                if travel_speed < _HULL_HEADING_MIN_TRAVEL_SPEED_MPS:
                    continue
                travel_bearing = math.degrees(math.atan2(delta_x, delta_z)) % 360
                heading_difference = abs(
                    (heading - travel_bearing + 180) % 360 - 180
                )
                if heading_difference <= _HULL_HEADING_ALIGNMENT_TOLERANCE_DEGREES:
                    continue
                heading_samples.append(
                    (sample, travel_bearing, heading_difference)
                )
            if heading_samples:
                figure.add_trace(
                    go.Scatter(
                        x=[
                            sample["position"]["x"]
                            for sample, _, _ in heading_samples
                        ],
                        y=[
                            sample["position"]["z"]
                            for sample, _, _ in heading_samples
                        ],
                        mode="markers",
                        name="Hull heading",
                        legendgroup=legend_group,
                        showlegend=False,
                        hoverinfo="skip",
                        meta={
                            "player_slot": window["player_slot"],
                            "trace_type": "hull_heading",
                        },
                        marker={
                            "symbol": "triangle-up",
                            "size": 8,
                            "color": vehicle_color,
                            "angle": [
                                sample["hull_heading_degrees"]
                                for sample, _, _ in heading_samples
                            ],
                            "angleref": "up",
                        },
                    )
                )
            for event in kill_events:
                event_time = event.get("time_ms")
                if (
                    event.get("killer_slot") != window["player_slot"]
                    or event.get("killer_vehicle") != vehicle
                    or event_time is None
                    or event_time
                    < window["start_ms"] - _KILL_POSITION_TOLERANCE_MS
                    or event_time
                    > window["end_ms"] + _KILL_POSITION_TOLERANCE_MS
                ):
                    continue
                position = _interpolate_position_at_time(samples, event_time)
                if position is None:
                    continue
                victim_username = event.get("victim_username")
                victim_slot = event.get("victim_slot")
                event_key = (
                    event.get("killer_slot"),
                    event.get("killer_vehicle"),
                    event_time,
                    victim_slot,
                    victim_username,
                    event.get("victim_vehicle"),
                )
                marker = {
                    "x": position[0],
                    "z": position[1],
                    "vehicle": vehicle,
                    "uid": uid,
                    "victim": victim_username
                    or (f"Slot {victim_slot}" if victim_slot is not None else "Unknown"),
                    "victim_vehicle": event.get("victim_vehicle")
                    or "Unknown vehicle",
                    "player_name": player_label,
                    "player_slot": window["player_slot"],
                    "time_ms": event_time,
                }
                kill_marker_candidates.setdefault(event_key, {})[
                    (uid, window_index)
                ] = marker

    kill_markers = [
        next(iter(candidates.values()))
        for candidates in kill_marker_candidates.values()
        if len(candidates) == 1
    ]

    if trace_count == 0:
        scope = "all players" if player_name is None else f"player {player_name!r}"
        raise ValueError(
            f"No mapped ground-sync movement found for {scope}."
        )
    kill_markers_by_slot: dict[int, list[dict[str, Any]]] = {}
    for marker in kill_markers:
        kill_markers_by_slot.setdefault(marker["player_slot"], []).append(marker)
    if kill_markers_by_slot:
        for player_slot, player_markers in kill_markers_by_slot.items():
            player_label = player_markers[0]["player_name"]
            figure.add_trace(
                go.Scatter(
                    x=[marker["x"] for marker in player_markers],
                    y=[marker["z"] for marker in player_markers],
                    mode="markers",
                    name="Kills",
                    showlegend=player_name is not None,
                    legendgroup=(
                        f"player-{player_slot}" if player_name is None else None
                    ),
                    meta={"player_slot": player_slot},
                    marker={
                        "symbol": "diamond",
                        "size": 12,
                        "color": _TEAM_SPAWN_COLORS.get(
                            (player_teams or {}).get(player_slot), "#6b7280"
                        ),
                    },
                    customdata=[
                        [
                            marker["player_name"],
                            (vehicle_display_names or {}).get(
                                marker["vehicle"], marker["vehicle"]
                            ),
                            marker["victim"],
                            (vehicle_display_names or {}).get(
                                marker["victim_vehicle"],
                                marker["victim_vehicle"],
                            ),
                            (vehicle_country_names or {}).get(
                                marker["victim_vehicle"], "Unavailable"
                            ),
                            f"{marker['time_ms'] / 1000:.2f} s",
                        ]
                        for marker in player_markers
                    ],
                    hovertemplate=(
                        "<b>Kill Event</b><br>"
                        "Killer: %{customdata[0]}<br>"
                        "Killer Vehicle: %{customdata[1]}<br>"
                        "Victim: %{customdata[2]}<br>"
                        "Victim Vehicle: %{customdata[3]}<br>"
                        "Victim Country: %{customdata[4]}<br>"
                        "Replay Time: %{customdata[5]}"
                        "<extra></extra>"
                    ),
                )
            )

    player_names_by_slot = {
        window["player_slot"]: window.get("player_name") or f"Slot {window['player_slot']}"
        for window in selected_windows
    }
    all_player_slots = set(player_names_by_slot)
    visible_author_team_slots = (
        all_player_slots & author_team_slots if author_team_slots is not None else set()
    )

    def build_title(player_slots: set[int], multiple_players_label: str) -> str:
        if len(player_slots) == 1:
            player_label = "Player"
            player_value = player_names_by_slot[next(iter(player_slots))]
        else:
            player_label = "Players"
            player_value = multiple_players_label
        return TitleBuilder.build_title(
            "Ground Vehicle Travel and Kills",
            filters=OrderedDict(
                [
                    (player_label, player_value),
                    ("Map", map_name),
                    ("Replay", replay_name),
                    ("Hull angle", "Shown when >1° from travel (≥1 m/s)"),
                ]
            ),
        )

    all_players_title = build_title(
        all_player_slots,
        "All players" if player_name is None else player_name,
    )
    figure.update_layout(
        title_text=all_players_title,
        width=get_graph_width(),
        height=700,
        margin={"r": 190, "b": 80},
        legend={
            "x": 1.02,
            "y": 1,
            "xanchor": "left",
            "yanchor": "top",
            "groupclick": "togglegroup",
        },
    )
    if map_bounds is not None:
        map_x_min, map_x_max, map_z_min, map_z_max = map_bounds
        plotted_x = [
            value for trace in figure.data for value in trace.x if value is not None
        ]
        plotted_z = [
            value for trace in figure.data for value in trace.y if value is not None
        ]
        x_extents = [map_x_min, map_x_max, *plotted_x]
        z_extents = [map_z_min, map_z_max, *plotted_z]
        if battle_area_bounds is not None:
            area_x_min, area_x_max, area_z_min, area_z_max = battle_area_bounds
            x_extents.extend((area_x_min, area_x_max))
            z_extents.extend((area_z_min, area_z_max))
        for _, team_zone_groups in spawn_zone_groups_by_team:
            for zones in team_zone_groups.values():
                for zone_x, zone_z, radius in zones:
                    x_extents.extend((zone_x - radius, zone_x + radius))
                    z_extents.extend((zone_z - radius, zone_z + radius))
        x_min, x_max = min(x_extents), max(x_extents)
        z_min, z_max = min(z_extents), max(z_extents)
        center_x = (x_min + x_max) / 2
        center_z = (z_min + z_max) / 2
        half_range = max(x_max - x_min, z_max - z_min) * 0.52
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
        figure.add_shape(
            type="rect",
            x0=map_x_min,
            x1=map_x_max,
            y0=map_z_min,
            y1=map_z_max,
            line={"color": "#64748b", "width": 2},
            fillcolor="rgba(0,0,0,0)",
            layer="below",
        )
        figure.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines",
                name="Datamined terrain bounds",
                line={"color": "#64748b", "width": 2},
                hoverinfo="skip",
            )
        )
        if battle_area_bounds is not None:
            area_x_min, area_x_max, area_z_min, area_z_max = battle_area_bounds
            figure.add_shape(
                type="rect",
                x0=area_x_min,
                x1=area_x_max,
                y0=area_z_min,
                y1=area_z_max,
                line={"color": "#f59e0b", "width": 2, "dash": "dash"},
                fillcolor="rgba(0,0,0,0)",
                layer="below",
            )
            figure.add_trace(
                go.Scatter(
                    x=[None],
                    y=[None],
                    mode="lines",
                    name="Mission battle area",
                    line={"color": "#f59e0b", "width": 2, "dash": "dash"},
                    hoverinfo="skip",
                )
            )
        for team, team_zone_groups in spawn_zone_groups_by_team:
            for spawn_index, zones in team_zone_groups.items():
                style = _TEAM_SPAWN_STYLES[team]
                for zone_x, zone_z, radius in zones:
                    figure.add_shape(
                        type="circle",
                        x0=zone_x - radius,
                        x1=zone_x + radius,
                        y0=zone_z - radius,
                        y1=zone_z + radius,
                        line={"color": style["line"], "width": 1.5},
                        fillcolor=style["fill"],
                        layer="below",
                    )
                figure.add_trace(
                    go.Scatter(
                        x=[zone[0] for zone in zones],
                        y=[zone[1] for zone in zones],
                        mode="markers",
                        name=f"Team {team} spawn {spawn_index:02d} zones",
                        marker={
                            "symbol": "circle-open",
                            "size": 8,
                            "color": style["line"],
                            "line": {"width": 2},
                        },
                        customdata=[
                            [team, zone[2], index]
                            for index, zone in enumerate(zones, start=1)
                        ],
                        hovertemplate=(
                            "<b>Spawn</b><br>"
                            "Team: %{customdata[0]}<br>"
                            f"Position (X, Z): (%{{x:.2f}}, %{{y:.2f}}) "
                            f"{coordinate_unit or 'units unverified'}<br>"
                            "Radius: %{customdata[1]:.2f} m<br>"
                            "Zone: %{customdata[2]}"
                            "<extra></extra>"
                        ),
                    )
                )
    else:
        figure.update_xaxes(title_text="World X (units unverified)")
        figure.update_yaxes(
            title_text="World Z (units unverified)",
            scaleanchor="x",
            scaleratio=1,
        )
    if player_name is None and visible_author_team_slots:
        author_team_title = build_title(
            visible_author_team_slots, "Author's team"
        )
        all_players_visibility = [True] * len(figure.data)
        author_team_visibility = [
            (
                trace.meta.get("player_slot") in visible_author_team_slots
                if isinstance(trace.meta, dict)
                else True
            )
            for trace in figure.data
        ]
        title_annotation_index = len(figure.layout.annotations)
        title_annotation_update = (
            f"annotations[{title_annotation_index}].text"
        )
        figure.update_layout(
            updatemenus=[
                {
                    "type": "buttons",
                    "direction": "right",
                    "x": 1.02,
                    "y": 1.04,
                    "xanchor": "left",
                    "yanchor": "bottom",
                    "active": 0,
                    "buttons": [
                        {
                            "label": "All players",
                            "method": "update",
                            "args": [
                                {"visible": all_players_visibility},
                                {title_annotation_update: all_players_title},
                            ],
                        },
                        {
                            "label": "Author's team",
                            "method": "update",
                            "args": [
                                {"visible": author_team_visibility},
                                {title_annotation_update: author_team_title},
                            ],
                        },
                    ],
                }
            ]
        )
    return figure


def _movement_result_for_test() -> dict[str, Any]:
    return {
        "ground_sync": {
            "tracks": {
                7: [
                    {
                        "time_ms": 1000,
                        "position": {"x": 1.0, "height": 3.0, "z": 2.0},
                        "identity": {
                            "player_slot": 2,
                            "player_name": "Ranol",
                            "vehicle": "test_tank",
                            "entity_id": 2055,
                            "mapping_confidence": "corroborated",
                        },
                    },
                    {
                        "time_ms": 2000,
                        "position": {"x": 4.0, "height": 3.5, "z": 6.0},
                        "identity": {
                            "player_slot": 2,
                            "player_name": "Ranol",
                            "vehicle": "test_tank",
                            "entity_id": 2055,
                            "mapping_confidence": "corroborated",
                        },
                    },
                    {
                        "time_ms": 3000,
                        "position": {"x": 99.0, "height": 0.0, "z": 99.0},
                        "identity": {
                            "player_slot": 3,
                            "player_name": "OtherPlayer",
                            "vehicle": "other_tank",
                            "entity_id": 2055,
                            "mapping_confidence": "corroborated",
                        },
                    },
                ],
                8: [
                    {
                        "time_ms": 5000,
                        "position": {"x": -2.0, "height": 1.0, "z": 8.0},
                        "identity": {
                            "player_slot": 2,
                            "player_name": "Ranol",
                            "vehicle": "another_tank",
                            "entity_id": 2056,
                            "mapping_confidence": "corroborated",
                        },
                    },
                ],
            },
            "identity_windows": {
                "7": [
                    {
                        "player_slot": 2,
                        "player_name": "Ranol",
                        "entity_id": 2055,
                        "vehicle": "test_tank",
                        "start_ms": 1000,
                        "end_ms": 2000,
                        "mapping_confidence": "corroborated",
                    },
                    {
                        "player_slot": 3,
                        "player_name": "OtherPlayer",
                        "entity_id": 2055,
                        "vehicle": "other_tank",
                        "start_ms": 3000,
                        "end_ms": 3000,
                        "mapping_confidence": "corroborated",
                    },
                ],
                "8": [
                    {
                        "player_slot": 2,
                        "player_name": "Ranol",
                        "entity_id": 2056,
                        "vehicle": "another_tank",
                        "start_ms": 5000,
                        "end_ms": 5000,
                        "mapping_confidence": "corroborated",
                    }
                ],
            },
        }
    }


def test_player_travel_figure_plots_only_selected_identity_windows() -> None:
    figure = create_player_travel_figure(
        _movement_result_for_test(),
        player_name="ranol",
        vehicle_display_names={
            "test_tank": "Test Tank",
            "another_tank": "Another Tank",
        },
        vehicle_country_names={
            "test_tank": "USA",
            "another_tank": "Sweden",
        },
        map_name="test_map",
        replay_name="sample.wrpl",
    )

    assert len(figure.data) == 2
    assert figure.data[0].name == "test_tank - UID 7 - window 1 (corroborated)"
    assert figure.data[0].line.color != figure.data[1].line.color
    assert figure.data[0].line.width == 4
    assert figure.data[0].mode == "lines"
    assert list(figure.data[0].x) == [1.0, 4.0]
    assert list(figure.data[0].y) == [2.0, 6.0]
    assert list(figure.data[0].customdata[0]) == [
        "Ranol",
        "Test Tank",
        "USA",
        "1.0 s",
        "(1.00, 2.00, 3.00) units unverified",
        "Unavailable",
        "Unavailable",
    ]
    assert figure.data[0].customdata[1][5] == "18.0 km/h"
    tooltip_fields = (
        "Player Name",
        "Tank Name",
        "Country",
        "Replay Time",
        "Position (X, Z, Elevation)",
        "Speed",
        "Hull Angle",
    )
    tooltip = figure.data[0].hovertemplate
    assert [tooltip.index(field) for field in tooltip_fields] == sorted(
        tooltip.index(field) for field in tooltip_fields
    )
    assert "Attribution basis" not in tooltip
    assert "Turret Angle" not in tooltip
    assert figure.data[1].name == (
        "another_tank - UID 8 - window 1 (corroborated)"
    )
    assert list(figure.data[1].x) == [-2.0]
    assert figure.layout.yaxis.scaleanchor == "x"
    assert figure.layout.xaxis.title.text == "World X (units unverified)"
    assert len(figure.layout.annotations) == 1
    assert "Ground Vehicle Travel and Kills" in figure.layout.annotations[0].text
    assert any(
        "Player: Ranol, Map: test_map, Replay: sample.wrpl" in item.text
        for item in figure.layout.annotations
    )
    assert any(
        "Hull angle: Shown when >1° from travel (≥1 m/s)" in item.text
        for item in figure.layout.annotations
    )


def test_player_travel_figure_shows_sparse_hull_heading_markers() -> None:
    movement_result = _movement_result_for_test()
    samples = movement_result["ground_sync"]["tracks"][7]
    samples[0]["hull_heading_degrees"] = 90.0
    samples[1]["hull_heading_degrees"] = 270.0

    figure = create_player_travel_figure(
        movement_result,
        player_name="Ranol",
    )

    heading_trace = next(
        trace
        for trace in figure.data
        if trace.meta and trace.meta.get("trace_type") == "hull_heading"
    )
    assert heading_trace.mode == "markers"
    assert heading_trace.marker.symbol == "triangle-up"
    assert heading_trace.marker.angleref == "up"
    assert list(heading_trace.marker.angle) == [90.0]
    assert list(heading_trace.x) == [1.0]
    assert list(heading_trace.y) == [2.0]


def test_player_travel_figure_hides_heading_aligned_with_travel() -> None:
    movement_result = _movement_result_for_test()
    samples = movement_result["ground_sync"]["tracks"][7]
    samples[0]["hull_heading_degrees"] = 37.5

    figure = create_player_travel_figure(
        movement_result,
        player_name="Ranol",
    )

    assert not any(
        trace.meta and trace.meta.get("trace_type") == "hull_heading"
        for trace in figure.data
    )


def test_player_travel_figure_places_kill_on_interpolated_path_position() -> None:
    movement_result = _movement_result_for_test()
    movement_result["kill_events"] = [
        {
            "killer_slot": 2,
            "killer_vehicle": "test_tank",
            "victim_slot": 3,
            "victim_username": "Target",
            "victim_vehicle": "target_vehicle",
            "time_ms": 1500,
        },
        {
            "killer_slot": 2,
            "killer_vehicle": "test_tank",
            "victim_slot": 4,
            "victim_username": "AtWindowStart",
            "time_ms": 950,
        },
        {
            "killer_slot": 2,
            "killer_vehicle": "test_tank",
            "time_ms": 2601,
            "victim_username": "OutsideWindow",
        },
        {
            "killer_slot": 3,
            "killer_vehicle": "other_tank",
            "time_ms": 3000,
            "victim_username": "OtherPlayer",
        },
    ]

    figure = create_player_travel_figure(
        movement_result,
        player_name="Ranol",
        player_teams={2: 1},
        vehicle_display_names={
            "test_tank": "Test Tank",
            "target_vehicle": "Target Tank",
        },
        vehicle_country_names={"target_vehicle": "Germany"},
    )

    kill_trace = next(trace for trace in figure.data if trace.name == "Kills")
    assert kill_trace.marker.symbol == "diamond"
    assert kill_trace.marker.color == "#0000ff"
    assert list(kill_trace.x) == [2.5, 1.0]
    assert list(kill_trace.y) == [4.0, 2.0]
    assert list(kill_trace.customdata[0]) == [
        "Ranol",
        "Test Tank",
        "Target",
        "Target Tank",
        "Germany",
        "1.50 s",
    ]
    assert kill_trace.customdata[1][2] == "AtWindowStart"
    assert kill_trace.customdata[1][5] == "0.95 s"
    kill_fields = (
        "Kill Event",
        "Killer:",
        "Killer Vehicle:",
        "Victim:",
        "Victim Vehicle:",
        "Victim Country:",
        "Replay Time:",
    )
    kill_tooltip = kill_trace.hovertemplate
    assert [kill_tooltip.index(field) for field in kill_fields] == sorted(
        kill_tooltip.index(field) for field in kill_fields
    )
    assert "Track UID" not in kill_tooltip


def test_player_travel_figure_plots_all_players_with_player_colors() -> None:
    movement_result = _movement_result_for_test()
    movement_result["ground_sync"]["tracks"][9] = [
        {
            "time_ms": 6000,
            "position": {"x": 5.0, "height": 1.0, "z": 7.0},
            "identity": {
                "player_slot": 2,
                "player_name": "Ranol",
                "vehicle": "test_tank",
                "entity_id": 2057,
                "mapping_confidence": "corroborated",
            },
        }
    ]
    movement_result["ground_sync"]["identity_windows"]["9"] = [
        {
            "player_slot": 2,
            "player_name": "Ranol",
            "entity_id": 2057,
            "vehicle": "test_tank",
            "start_ms": 6000,
            "end_ms": 6000,
            "mapping_confidence": "corroborated",
        }
    ]
    movement_result["kill_events"] = [
        {
            "killer_slot": 2,
            "killer_vehicle": "test_tank",
            "victim_slot": 3,
            "victim_username": "Target",
            "victim_vehicle": "target_vehicle",
            "time_ms": 1500,
        },
        {
            "killer_slot": 3,
            "killer_vehicle": "other_tank",
            "victim_slot": 2,
            "victim_username": "Ranol",
            "victim_vehicle": "test_tank",
            "time_ms": 3000,
        },
    ]

    figure = create_player_travel_figure(
        movement_result,
        player_name=None,
        vehicle_display_names={
            "test_tank": "Test Tank",
            "other_tank": "Other Tank",
            "another_tank": "Another Tank",
        },
        author_team_slots={2},
        player_teams={2: 1, 3: 2},
        map_name="avg_vlaanderen",
        replay_name="sample.wrpl",
    )

    movement_traces = [
        trace
        for trace in figure.data
        if trace.mode == "lines" and trace.name != "Datamined terrain bounds"
    ]
    assert [trace.name for trace in movement_traces] == [
        "Test Tank",
        "Other Tank",
        "Another Tank",
        "Test Tank",
    ]
    assert movement_traces[0].line.color == movement_traces[2].line.color
    assert movement_traces[0].line.color != movement_traces[1].line.color
    assert movement_traces[0].line.color == movement_traces[3].line.color
    assert [trace.showlegend for trace in movement_traces] == [
        True,
        True,
        True,
        False,
    ]
    assert movement_traces[0].legendgroup == movement_traces[2].legendgroup
    assert movement_traces[0].legendgroup == movement_traces[3].legendgroup
    assert movement_traces[0].legendgroup != movement_traces[1].legendgroup
    assert movement_traces[0].legendgrouptitle.text == "Ranol"
    assert movement_traces[1].legendgrouptitle.text == "OtherPlayer"
    assert movement_traces[2].legendgrouptitle.text is None
    kill_traces = [trace for trace in figure.data if trace.name == "Kills"]
    assert sorted(event[0] for trace in kill_traces for event in trace.customdata) == [
        "OtherPlayer",
        "Ranol",
    ]
    assert all(trace.marker.symbol == "diamond" for trace in kill_traces)
    assert {
        trace.meta["player_slot"]: trace.marker.color for trace in kill_traces
    } == {
        2: "#0000ff",
        3: "#FF5A00",
    }
    assert sorted(
        trace.name for trace in figure.data if "spawn" in trace.name.casefold()
    ) == [
        "Team 1 spawn 01 zones",
        "Team 1 spawn 02 zones",
        "Team 2 spawn 01 zones",
        "Team 2 spawn 02 zones",
    ]
    team_spawn_colors = {1: "#0000ff", 2: "#FF5A00"}
    spawn_traces = [
        trace for trace in figure.data if "spawn" in trace.name.casefold()
    ]
    first_spawn = spawn_traces[0]
    assert first_spawn.customdata[0][0] == 1
    assert first_spawn.customdata[0][1] > 0
    assert first_spawn.customdata[0][2] == 1
    spawn_fields = (
        "Spawn",
        "Team:",
        "Position (X, Z):",
        "Radius:",
        "Zone:",
    )
    spawn_tooltip = first_spawn.hovertemplate
    assert [spawn_tooltip.index(field) for field in spawn_fields] == sorted(
        spawn_tooltip.index(field) for field in spawn_fields
    )
    for trace in spawn_traces:
        team = int(trace.name.split()[1])
        assert trace.marker.color == team_spawn_colors[team]
    circle_shapes = [
        shape for shape in figure.layout.shapes if shape.type == "circle"
    ]
    team_1_circle_count = sum(
        len(zones)
        for zones in DATAMINE_SPAWN_ZONES["avg_vlaanderen"][1].values()
    )
    assert all(
        shape.line.color == team_spawn_colors[1]
        and shape.fillcolor == "rgba(0, 0, 255, 0.12)"
        for shape in circle_shapes[:team_1_circle_count]
    )
    assert all(
        shape.line.color == team_spawn_colors[2]
        and shape.fillcolor == "rgba(255, 90, 0, 0.12)"
        for shape in circle_shapes[team_1_circle_count:]
    )
    assert any(
        "Players: All players, Map: avg_vlaanderen, Replay: sample.wrpl"
        in item.text
        for item in figure.layout.annotations
    )
    menu = figure.layout.updatemenus[0]
    assert [button.label for button in menu.buttons] == [
        "All players",
        "Author's team",
    ]
    all_players_title = menu.buttons[0].args[1]["annotations[0].text"]
    author_team_title = menu.buttons[1].args[1]["annotations[0].text"]
    assert "Players: All players" in all_players_title
    assert "Player: Ranol" in author_team_title
    author_team_visibility = menu.buttons[1].args[0]["visible"]
    assert len(author_team_visibility) == len(figure.data)
    for trace, visible in zip(figure.data, author_team_visibility):
        if isinstance(trace.meta, dict):
            assert visible is (trace.meta["player_slot"] == 2)
        else:
            assert visible is True

    plural_team_figure = create_player_travel_figure(
        movement_result,
        player_name=None,
        vehicle_display_names={
            "test_tank": "Test Tank",
            "other_tank": "Other Tank",
            "another_tank": "Another Tank",
        },
        author_team_slots={2, 3},
    )
    plural_team_title = plural_team_figure.layout.updatemenus[0].buttons[1].args[1][
        "annotations[0].text"
    ]
    assert "Players: Author's team" in plural_team_title


def test_all_player_graph_requires_display_names_for_every_vehicle() -> None:
    with pytest.raises(
        ValueError,
        match="Vehicle display names are required for an all-player graph",
    ):
        create_player_travel_figure(
            _movement_result_for_test(),
            player_name=None,
        )


def test_player_travel_figure_omits_kills_with_multiple_candidate_paths() -> None:
    movement_result = _movement_result_for_test()
    duplicate_window = dict(
        movement_result["ground_sync"]["identity_windows"]["7"][0]
    )
    movement_result["ground_sync"]["identity_windows"]["7"].append(
        duplicate_window
    )
    movement_result["kill_events"] = [
        {
            "killer_slot": 2,
            "killer_vehicle": "test_tank",
            "victim_slot": 3,
            "victim_username": "Target",
            "victim_vehicle": "target_vehicle",
            "time_ms": 1500,
        }
    ]

    figure = create_player_travel_figure(movement_result, player_name="Ranol")

    assert all(trace.name != "Kills" for trace in figure.data)
    assert len(figure.layout.annotations) == 1


def test_player_kill_events_convert_replay_time_and_keep_only_player_kills() -> None:
    replay_start = datetime(2026, 12, 14, 23, 33, 58)
    player = Player(
        username="Ranol",
        slot=10,
        kills={
            "vehicles": [
                {
                    "killer_slot": 10,
                    "killer_vehicle": "sw_pvkv_m43_1946",
                    "victim_slot": 11,
                    "victim_username": "Target",
                    "victim_vehicle": "ussr_kv_1s",
                    "time_utc": replay_start + timedelta(milliseconds=698135),
                },
                {
                    "killer_slot": 11,
                    "killer_vehicle": "other_tank",
                    "time_utc": replay_start + timedelta(seconds=10),
                },
            ]
        },
    )

    assert _player_kill_events(player, replay_start) == [
        {
            "killer_slot": 10,
            "killer_vehicle": "sw_pvkv_m43_1946",
            "victim_slot": 11,
            "victim_username": "Target",
            "victim_vehicle": "ussr_kv_1s",
            "time_ms": 698135,
        }
    ]


def test_known_map_shows_full_bounds_and_mission_area_without_clipping() -> None:
    movement_result = _movement_result_for_test()
    movement_result["ground_sync"]["tracks"][7][0]["position"].update(
        {"x": -100.0, "z": 4200.0}
    )

    figure = create_player_travel_figure(
        movement_result,
        player_name="Ranol",
        map_name="avg_iberian_castle",
        level_settings=(
            "gamedata/missions/cta/tanks/iberian_castle/iberian_castle_dom.blk"
        ),
    )

    assert figure.layout.xaxis.title.text == "World X (m)"
    assert figure.layout.yaxis.title.text == "World Z (m)"
    assert figure.layout.xaxis.range[0] < -100
    assert figure.layout.xaxis.range[1] > 4096
    assert figure.layout.yaxis.range[0] < 0
    assert figure.layout.yaxis.range[1] > 4200
    assert (figure.layout.shapes[0].x0, figure.layout.shapes[0].x1) == (
        0.0,
        4096.0,
    )
    assert (figure.layout.shapes[1].x0, figure.layout.shapes[1].x1) == (
        250.0,
        3450.0,
    )
    assert figure.data[-1].name == "Mission battle area"


def test_normandy_shows_player_team_spawn_zones_and_full_mission_area() -> None:
    figure = create_player_travel_figure(
        _movement_result_for_test(),
        player_name="Ranol",
        map_name="avg_normandy",
        level_settings=(
            "gamedata/missions/cta/tanks/normandy/normandy_conq2.blk"
        ),
        player_team=2,
    )

    spawn_traces = [
        trace for trace in figure.data if "spawn" in trace.name.casefold()
    ]
    assert [trace.name for trace in spawn_traces] == [
        "Team 2 spawn 01 zones",
        "Team 2 spawn 02 zones",
    ]
    assert all(len(trace.x) == 1 for trace in spawn_traces)
    assert (1695.51, 3120.81) in list(
        zip(spawn_traces[1].x, spawn_traces[1].y)
    )
    assert sum(shape.type == "circle" for shape in figure.layout.shapes) == 2
    assert (figure.layout.shapes[0].x0, figure.layout.shapes[0].x1) == (
        0.0,
        4096.0,
    )
    assert (figure.layout.shapes[1].x0, figure.layout.shapes[1].x1) == (
        885.0,
        3685.0,
    )
    assert figure.layout.xaxis.range[0] < 0
    assert figure.layout.yaxis.range[1] > 4780


def test_flanders_uses_verified_spawn_side_for_replay_team() -> None:
    figure = create_player_travel_figure(
        _movement_result_for_test(),
        player_name="Ranol",
        map_name="avg_vlaanderen",
        player_team=1,
    )

    spawn_traces = [
        trace for trace in figure.data if "spawn" in trace.name.casefold()
    ]
    assert [trace.name for trace in spawn_traces] == [
        "Team 2 spawn 01 zones",
        "Team 2 spawn 02 zones",
    ]
    assert all(len(trace.x) == 1 for trace in spawn_traces)
    assert (449.359, 1816.97) in list(
        zip(spawn_traces[0].x, spawn_traces[0].y)
    )
    assert (1504.55, 1777.0) in list(
        zip(spawn_traces[1].x, spawn_traces[1].y)
    )
    assert sum(shape.type == "circle" for shape in figure.layout.shapes) == 2
    assert (figure.layout.shapes[0].x0, figure.layout.shapes[0].x1) == (
        0.0,
        2048.0,
    )


def test_player_travel_figure_labels_activation_aligned_attribution() -> None:
    movement_result = _movement_result_for_test()
    movement_result["ground_sync"]["identity_windows"]["7"][0][
        "mapping_basis"
    ] = "activation-aligned"

    figure = create_player_travel_figure(movement_result, player_name="Ranol")

    assert figure.data[0].name.endswith("(corroborated, activation-aligned)")
    assert "Player Name" in figure.data[0].hovertemplate
    assert "Attribution basis" not in figure.data[0].hovertemplate


def test_player_travel_figure_omits_overlapping_unaligned_vehicle_tracks() -> None:
    movement_result = _movement_result_for_test()
    ground_sync = movement_result["ground_sync"]
    ground_sync["identity_windows"]["7"][0].update(
        {"mapping_basis": "activation-aligned", "end_ms": 3000}
    )
    ground_sync["tracks"][8][0]["identity"] = {
        "entity_id": 2056,
        "attribution_status": "ambiguous",
        "ambiguity_reason": "overlaps_activation_aligned_same_vehicle",
    }
    ground_sync["ambiguous_identity_windows"] = [
        {
            "uid": 8,
            "entity_id": 2056,
            "player_slot": 2,
            "vehicle": "test_tank",
            "start_ms": 1500,
            "end_ms": 2000,
            "ground_samples": 1,
        }
    ]

    figure = create_player_travel_figure(movement_result, player_name="Ranol")

    assert len(figure.data) == 1
    assert "UID 7" in figure.data[0].name
    assert len(figure.layout.annotations) == 1


def test_player_travel_figure_rejects_names_without_mapped_samples() -> None:
    with pytest.raises(
        ValueError,
        match="No mapped ground-sync movement found for player 'MissingPlayer'",
    ):
        create_player_travel_figure(
            _movement_result_for_test(), player_name="MissingPlayer"
        )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Render diagnostic tank travel paths for replay players."
    )
    parser.add_argument("replay", type=Path, help="Path to a War Thunder .wrpl replay")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--player-name",
        help="Player username to plot (matched case-insensitively)",
    )
    selection.add_argument(
        "--all-players",
        action="store_true",
        help="Plot every player with mapped ground-sync movement",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="HTML output path (defaults to an output filename based on the selection)",
    )
    args = parser.parse_args(argv)

    service_factory = ServiceFactory()
    replay = service_factory.get_replay_parser_service().parse_replay_file(args.replay)
    player = None
    if not args.all_players:
        matching_players = [
            replay_player
            for replay_player in replay.players
            if replay_player.username.casefold() == args.player_name.casefold()
        ]
        if not matching_players:
            parser.error(
                f"Player {args.player_name!r} was not found in {args.replay}."
            )
        if len(matching_players) > 1:
            slots = [replay_player.slot for replay_player in matching_players]
            parser.error(
                f"Player name {args.player_name!r} is ambiguous across replay slots {slots}."
            )
        player = matching_players[0]
        if player.slot is None:
            raise ValueError(f"Player {player.username!r} has no replay slot.")

    movement_result = extract_movement_data(
        args.replay,
        players=replay.players,
        replay_start_time=replay.start_time,
    )
    movement_result["kill_events"] = (
        [
            event
            for replay_player in replay.players
            for event in _player_kill_events(replay_player, replay.start_time)
        ]
        if args.all_players
        else _player_kill_events(player, replay.start_time)
    )
    vehicle_display_names = None
    vehicle_country_names = None
    author_team_slots = None
    if args.all_players:
        if replay.start_time is None:
            raise ValueError(
                "Replay start time is required to select vehicle display names."
            )
        if replay.author.team is not None:
            author_team_slots = {
                replay_player.slot
                for replay_player in replay.players
                if replay_player.slot is not None
                and replay_player.team == replay.author.team
            }
    path_vehicle_names = {
        window["vehicle"]
        for windows in movement_result["ground_sync"]["identity_windows"].values()
        for window in windows
    }
    path_vehicle_names.update(
        vehicle_name
        for event in movement_result["kill_events"]
        for vehicle_name in (
            event.get("killer_vehicle"),
            event.get("victim_vehicle"),
        )
        if vehicle_name
    )
    if replay.start_time is not None:
        vehicle_metadata = service_factory.get_vehicle_service().get_all_vehicles(
            search_datetime=replay.start_time
        )
        vehicle_display_names = {
            vehicle_name: vehicle_metadata[vehicle_name].name
            for vehicle_name in path_vehicle_names
            if vehicle_name in vehicle_metadata
        }
        vehicle_country_names = {
            vehicle_name: vehicle_metadata[vehicle_name].country.value
            for vehicle_name in path_vehicle_names
            if vehicle_name in vehicle_metadata
        }
    figure = create_player_travel_figure(
        movement_result,
        player.username if player else None,
        vehicle_display_names=vehicle_display_names,
        vehicle_country_names=vehicle_country_names,
        author_team_slots=author_team_slots,
        player_teams={
            replay_player.slot: replay_player.team
            for replay_player in replay.players
            if replay_player.slot is not None and replay_player.team is not None
        },
        map_name=replay.level,
        replay_name=args.replay.name,
        level_settings=replay.level_settings,
        player_team=player.team if player else None,
    )
    safe_player_name = "all_players"
    if player:
        safe_player_name = re.sub(
            r"[^A-Za-z0-9._-]+", "_", player.username
        ).strip("._-")
        if not safe_player_name:
            safe_player_name = "player"
    output_path = args.output or (
        Path(__file__).resolve().parents[2]
        / "output"
        / (
            f"replay_movement_{safe_player_name}.html"
            if player is None
            else f"replay_movement_{safe_player_name}_slot_{player.slot}.html"
        )
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    figure.write_html(output_path)
    label = "for all players" if player is None else f"for {player.username}"
    print(f"Saved travel graph {label} to {output_path}")


if __name__ == "__main__":
    main()
