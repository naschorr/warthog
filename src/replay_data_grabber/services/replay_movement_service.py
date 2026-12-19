from collections import defaultdict
from pathlib import Path
from typing import Any

from src.replay_data_grabber.models import (
    MovementOrientationSamples,
    MovementPositionSamples,
    MovementSamples,
    MovementTrack,
    PlayerMovement,
    Replay,
)
from src.replay_data_grabber.services.replay_movement_decoder_service import (
    extract_movement_data,
)


def populate_player_movement(replay_path: Path, replay: Replay) -> None:
    """Populate canonical movement tracks from attributed ground-sync samples."""
    extracted = extract_movement_data(
        replay_path,
        players=replay.players,
        replay_start_time=replay.start_time,
    )
    ground_sync = extracted["ground_sync"]
    players_by_slot = {
        player.slot: player for player in replay.players if player.slot is not None
    }

    grouped_tracks: dict[
        tuple[int, int, str, int],
        dict[str, Any],
    ] = {}
    for uid_text, windows in sorted(
        ground_sync["identity_windows"].items(),
        key=lambda item: int(item[0]),
    ):
        uid = int(uid_text)
        raw_track = ground_sync["tracks"].get(uid, [])
        for window in windows:
            player_slot = window.get("player_slot")
            entity_id = window.get("entity_id")
            vehicle = window.get("vehicle")
            if player_slot not in players_by_slot or entity_id is None or not vehicle:
                continue

            life_start_offset = window.get("life_start_offset", window["start_ms"])
            group_key = (
                player_slot,
                entity_id,
                vehicle,
                life_start_offset,
            )
            group = grouped_tracks.setdefault(
                group_key,
                {
                    "player": players_by_slot[player_slot],
                    "first_time_ms": window["start_ms"],
                    "spawn_times": set(),
                    "samples": {},
                },
            )
            group["first_time_ms"] = min(group["first_time_ms"], window["start_ms"])
            if window.get("spawn_time_ms") is not None:
                group["spawn_times"].add(window["spawn_time_ms"])

            for sample in raw_track:
                identity = sample.get("identity", {})
                if not (
                    window["start_ms"] <= sample["time_ms"] <= window["end_ms"]
                    and identity.get("player_slot") == player_slot
                    and identity.get("entity_id") == entity_id
                    and identity.get("vehicle") == vehicle
                    and identity.get("attribution_status") is None
                ):
                    continue
                previous = group["samples"].get(sample["time_ms"])
                if previous is None or _sample_priority(sample) > _sample_priority(
                    previous
                ):
                    group["samples"][sample["time_ms"]] = sample

    tracks_by_player: dict[
        int, list[tuple[tuple[int, int, str, int], dict[str, Any]]]
    ] = defaultdict(list)
    for key, group in grouped_tracks.items():
        if group["samples"]:
            tracks_by_player[key[0]].append((key, group))

    for player in replay.players:
        player.movement = PlayerMovement()
    for player_slot, groups in tracks_by_player.items():
        groups.sort(
            key=lambda item: (
                item[1]["first_time_ms"],
                item[0][1],
                item[0][2],
                item[0][3],
            )
        )
        for life_index, (group_key, group) in enumerate(groups, start=1):
            samples = [
                group["samples"][time_ms] for time_ms in sorted(group["samples"])
            ]
            yaw_values = [sample.get("hull_heading_degrees") for sample in samples]
            orientation = (
                MovementOrientationSamples(yaw_deg=yaw_values)
                if any(value is not None for value in yaw_values)
                else None
            )
            movement_samples = MovementSamples(
                t_ms=[sample["time_ms"] for sample in samples],
                position=MovementPositionSamples(
                    x_m=[sample["position"]["x"] for sample in samples],
                    y_m=[sample["position"]["height"] for sample in samples],
                    z_m=[sample["position"]["z"] for sample in samples],
                ),
                orientation=orientation,
            )
            spawn_times = group["spawn_times"]
            players_by_slot[player_slot].movement.tracks.append(
                MovementTrack(
                    entity_type="ground_vehicle",
                    entity_name=group_key[2],
                    life_index=life_index,
                    spawn_time_ms=(
                        next(iter(spawn_times)) if len(spawn_times) == 1 else None
                    ),
                    samples=movement_samples,
                )
            )


def _sample_priority(sample: dict[str, Any]) -> tuple[int, int]:
    identity = sample.get("identity", {})
    confidence = identity.get("mapping_confidence") == "corroborated"
    has_yaw = sample.get("hull_heading_degrees") is not None
    return int(confidence), int(has_yaw)
