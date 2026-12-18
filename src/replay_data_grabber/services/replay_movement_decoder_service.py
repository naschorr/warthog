"""Decode and attribute ground-vehicle movement samples from .wrpl streams."""

from __future__ import annotations

import bisect
import math
import statistics
import struct
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import src.replay_data_grabber.services.replay_stream_decoder_service as decoder_module
from src.replay_data_grabber.models import Player
from src.replay_data_grabber.services.replay_stream_decoder_service import (
    ReplayStreamDecoderService,
)

_POSITION_MARKER = bytes.fromhex("02 58 d7 f0")
_POSITION_RECORD_SIZE = 34
_GROUND_MESSAGE_IDS = {0xF073, 0xF074}
_GROUND_UID_LIMIT = 2048
_GROUND_HISTORY_SIZE = 32
_GROUND_MAX_DELTA_SIZE = 64 * 1024
_GROUND_MAX_BODY_SIZE = 1024 * 1024
_IDENTITY_TRACK_GAP_MS = 5000
_ACTIVATION_FIRST_SAMPLE_WINDOW_MS = 5000
_DEATH_TIME_TICK_TOLERANCE_MS = 500
_INITIAL_OWNER_EVENT_BRACKET_MAX_MS = 500
_INITIAL_OWNER_EVENT_BRACKET_MAX_DISTANCE_M = 20.0


class _BitReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0

    def read_bits(self, count: int) -> int:
        if count < 0 or self.position + count > len(self.data) * 8:
            raise ValueError("ground-sync bitstream ended unexpectedly")
        value = 0
        for _ in range(count):
            value = (value << 1) | (
                (self.data[self.position >> 3] >> (7 - (self.position & 7))) & 1
            )
            self.position += 1
        return value

    def skip_bits(self, count: int) -> None:
        if count < 0 or self.position + count > len(self.data) * 8:
            raise ValueError("ground-sync field exceeds its enclosing payload")
        self.position += count

    def read_bytes(self, count: int) -> bytes:
        if count < 0:
            raise ValueError("negative ground-sync byte count")
        return bytes(self.read_bits(8) for _ in range(count))

    def read_u8(self) -> int:
        return self.read_bits(8)

    def read_u16(self) -> int:
        return int.from_bytes(self.read_bytes(2), "little")

    def read_u32(self) -> int:
        return int.from_bytes(self.read_bytes(4), "little")

    def read_f32(self) -> float:
        return struct.unpack("<f", self.read_bytes(4))[0]

    def read_compressed(self) -> int:
        value = 0
        shift = 0
        for _ in range(10):
            byte = self.read_u8()
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value
            shift += 7
        raise ValueError("ground-sync variable-length integer is too long")

    def align(self) -> None:
        self.position = (self.position + 7) & ~7


def _read_packet_size(data: bytes, offset: int) -> tuple[int, int]:
    if offset >= len(data):
        raise ValueError("missing packet size")
    first = data[offset]
    if first & 0x80:
        return first & 0x7F, offset + 1
    if first & 0x40:
        if offset + 2 > len(data):
            raise ValueError("truncated packet size")
        return (((first << 8) | data[offset + 1]) ^ 0x4000), offset + 2
    if first & 0x20:
        if offset + 3 > len(data):
            raise ValueError("truncated packet size")
        return (
            ((first << 16) | (data[offset + 1] << 8) | data[offset + 2])
            ^ 0x200000,
            offset + 3,
        )
    if first & 0x10:
        if offset + 4 > len(data):
            raise ValueError("truncated packet size")
        return (
            (
                (first << 24)
                | (data[offset + 1] << 16)
                | (data[offset + 2] << 8)
                | data[offset + 3]
            )
            ^ 0x10000000,
            offset + 4,
        )
    if offset + 4 > len(data):
        raise ValueError("truncated packet size")
    return struct.unpack_from("<I", data, offset + 1)[0], offset + 4


def _iter_packets(data: bytes):
    offset = 0
    previous_time_ms = 0
    while offset < len(data):
        size, body_start = _read_packet_size(data, offset)
        end = body_start + size
        if size <= 0 or end > len(data):
            raise ValueError(f"invalid packet size {size} at stream offset {offset}")
        header = data[body_start]
        if header & 0x10:
            packet_type = header ^ 0x10
            header_size = 2
            time_ms = previous_time_ms
        else:
            if size < 6:
                raise ValueError(f"short timestamp header at stream offset {offset}")
            packet_type = header
            header_size = 6
            time_ms = struct.unpack_from("<I", data, body_start + 2)[0]
        previous_time_ms = time_ms
        yield packet_type, time_ms, body_start + header_size, end
        offset = end


def _read_ground_chunk_bits(reader: _BitReader, count: int) -> int:
    value = 0
    shift = 0
    remaining = count
    while remaining:
        width = min(8, remaining)
        value |= reader.read_bits(width) << shift
        shift += 8
        remaining -= width
    return value


def _decode_ground_rle(data: bytes) -> bytes:
    if not data or data[-1] not in (111, 222):
        raise ValueError("invalid ground-sync delta RLE trailer")
    output = bytearray()
    output_bits = 0
    code = -1
    repeat_value = -1
    limit = len(data) - 1
    for index, byte in enumerate(data[:limit]):
        pair_count = 1 if index == limit - 1 and data[-1] == 111 else 2
        for pair_index in range(pair_count):
            first = (byte >> (pair_index * 4)) & 3
            second = (byte >> (pair_index * 4 + 2)) & 3
            count = 0
            if code != 4:
                code = first
            if code == 0:
                count = second + 3
                first = second = 0
            elif code == 3:
                count = second + 7
                first = second = 0
            elif code == 1:
                code = 4
                repeat_value = second
                count = 1
                first = second
            elif code == 2:
                count = 1
                first = second
            elif code == 4:
                code = -1
                count = 39 if repeat_value == 0 and first == 0 and second == 0 else 2
            if output_bits + count * 2 > _GROUND_MAX_DELTA_SIZE * 8:
                raise ValueError("ground-sync delta expands beyond size limit")
            for item in range(count):
                value = first if item % 2 == 0 else second
                byte_index = output_bits >> 3
                if byte_index == len(output):
                    output.append(0)
                output[byte_index] |= value << (output_bits & 7)
                output_bits += 2
    return bytes(output[: (output_bits + 7) // 8])


def _apply_ground_delta(
    history: list[tuple[int, bytes] | None],
    full: bool,
    packet_delta: int,
    packet_number: int,
    packed: bytes,
) -> bytes:
    if full:
        record = packed
    else:
        base_number = (packet_number - packet_delta) & 0x1FFF
        entry = history[base_number % _GROUND_HISTORY_SIZE]
        if entry is None or entry[0] != base_number:
            raise ValueError(f"ground-sync delta base {base_number} is unavailable")
        delta = _decode_ground_rle(packed)
        base = entry[1]
        record = bytes(
            (base[index] if index < len(base) else 0)
            ^ (delta[index] if index < len(delta) else 0)
            for index in range(max(len(base), len(delta)))
        )
    history[packet_number % _GROUND_HISTORY_SIZE] = (
        packet_number & 0x1FFF,
        record,
    )
    return record


def _decode_ground_position(
    data: bytes, has_direction_floats: bool
) -> dict[str, Any] | None:
    reader = _BitReader(data)
    reader.read_u8()
    if not reader.read_bits(1):
        return None

    direction_floats = None
    direction_history = None
    direction_u16 = None
    if has_direction_floats:
        direction_floats = [reader.read_f32() for _ in range(4)]
        if not all(math.isfinite(value) for value in direction_floats):
            raise ValueError("invalid ground-sync direction floats")
        if reader.read_bits(1):
            direction_history = [reader.read_f32() for _ in range(21)]
            if not all(math.isfinite(value) for value in direction_history):
                raise ValueError("invalid ground-sync direction history")
    else:
        direction_u16 = [reader.read_u16() for _ in range(3)]

    reader.read_bits(1)
    full_position = reader.read_bits(1)
    if full_position:
        x, y, z = (reader.read_f32() for _ in range(3))
    else:
        first = reader.read_u32()
        second = reader.read_u32()
        x = max(-1.0, min(1.0, (first >> 10) * 4.7683727e-7 - 1.0)) * 36000
        y = (((first & 0x3FF) << 10) | (second >> 22)) * 0.007629402 - 100
        z = max(-1.0, min(1.0, (second & 0x3FFFFF) * 4.7683727e-7 - 1.0)) * 36000
    if not all(math.isfinite(value) and abs(value) <= 1_000_000 for value in (x, y, z)):
        raise ValueError("invalid ground-sync position")
    hull_heading_degrees = (
        (direction_u16[0] * 360.0 / 65536.0 + 90.0) % 360.0
        if direction_u16 is not None
        else None
    )
    return {
        "position": {"x": round(x, 3), "height": round(y, 3), "z": round(z, 3)},
        "direction_floats": direction_floats,
        "direction_history_floats": direction_history,
        "direction_u16": direction_u16,
        "hull_heading_degrees": (
            round(hull_heading_degrees, 3)
            if hull_heading_degrees is not None
            else None
        ),
    }


def _read_ground_turrets(
    reader: _BitReader, turret_count: int
) -> list[dict[str, Any]]:
    turrets = []
    for _ in range(turret_count):
        if not reader.read_bits(1):
            continue
        turret_index = reader.read_u8()
        state_words = [reader.read_u32(), reader.read_u32()]
        ammo_count = reader.read_u8()
        reader.skip_bits(ammo_count * 16)
        turrets.append(
            {
                "raw_tag": turret_index,
                "state_words": state_words,
                "ammo_word_count": ammo_count,
            }
        )
    return turrets


def _parse_ground_packet(
    payload: bytes,
    time_ms: int,
    histories: dict[int, list[tuple[int, bytes] | None]],
) -> tuple[list[dict[str, Any]], int]:
    reader = _BitReader(payload[4:])
    body_bit_count = reader.read_compressed()
    reader.align()
    body_byte_count = (body_bit_count + 7) // 8
    if (
        body_byte_count <= 0
        or body_byte_count > _GROUND_MAX_BODY_SIZE
        or reader.position + body_byte_count * 8 > len(reader.data) * 8
    ):
        raise ValueError("invalid ground-sync body length")
    body = _BitReader(reader.read_bytes(body_byte_count))
    lower_uid = body.read_u16()
    upper_uid = body.read_u16()
    body.read_u32()
    body.read_u16()
    if not lower_uid < upper_uid <= _GROUND_UID_LIMIT:
        raise ValueError(f"invalid ground-sync UID range [{lower_uid}, {upper_uid})")

    samples: list[dict[str, Any]] = []
    updates = 0
    for uid in range(lower_uid, upper_uid):
        if not body.read_bits(1):
            continue
        updates += 1
        body.read_bits(1)
        if body.read_bits(1):
            body.skip_bits(4)
        flag_a = body.read_bits(1)
        flag_b = body.read_bits(1)
        if flag_a and flag_b:
            continue
        body.read_bits(1)
        has_direction_floats = bool(body.read_bits(1))
        turret_count = body.read_u8()
        compressed = body.read_bits(1)
        if not compressed:
            raise ValueError(f"ground UID {uid} has an uncompressed body")
        full = bool(body.read_bits(1))
        packet_delta = _read_ground_chunk_bits(body, 5)
        packet_number = _read_ground_chunk_bits(body, 13)
        delta_size = body.read_compressed()
        body.align()
        if (
            delta_size <= 0
            or delta_size > _GROUND_MAX_DELTA_SIZE
            or body.position + delta_size * 8 > len(body.data) * 8
        ):
            raise ValueError(f"invalid ground UID {uid} delta length {delta_size}")
        packed = body.read_bytes(delta_size)
        history = histories.setdefault(uid, [None] * _GROUND_HISTORY_SIZE)
        record = _apply_ground_delta(
            history, full, packet_delta, packet_number, packed
        )
        decoded = _decode_ground_position(record, has_direction_floats)
        point4_floats = None
        if body.read_bits(1):
            point4_floats = [body.read_f32() for _ in range(4)]
            if not all(math.isfinite(value) for value in point4_floats):
                raise ValueError("invalid ground-sync point4 floats")
        turret_states = (
            _read_ground_turrets(body, turret_count)
            if body.read_bits(1)
            else []
        )
        if body.read_bits(1) and body.read_bits(1):
            seeker_size = body.read_u32()
            if seeker_size > _GROUND_MAX_BODY_SIZE:
                raise ValueError("ground-sync seeker data exceeds size limit")
            body.skip_bits(seeker_size * 8)
        body.align()
        if decoded is not None:
            samples.append(
                {
                    "uid": uid,
                    "time_ms": time_ms,
                    **decoded,
                    "point4_floats": point4_floats,
                    "turret_states": turret_states,
                }
            )
    return samples, updates


def _parse_ground_sync(stream_data: bytes) -> dict[str, Any]:
    histories: dict[int, list[tuple[int, bytes] | None]] = {}
    tracks: dict[int, list[dict[str, Any]]] = defaultdict(list)
    stats: dict[str, Any] = {
        "packets": 0,
        "updates": 0,
        "samples": 0,
        "uids": 0,
        "direction_float_samples": 0,
        "direction_history_samples": 0,
        "direction_u16_samples": 0,
        "point4_samples": 0,
        "turret_state_records": 0,
        "errors": 0,
        "error_examples": [],
    }
    for packet_type, time_ms, payload_start, packet_end in _iter_packets(stream_data):
        if packet_type != 4:
            continue
        payload = stream_data[payload_start:packet_end]
        if len(payload) < 8 or payload[:2] != b"\x02\x58":
            continue
        message_id = int.from_bytes(payload[2:4], "little")
        if message_id not in _GROUND_MESSAGE_IDS:
            continue
        stats["packets"] += 1
        try:
            samples, updates = _parse_ground_packet(payload, time_ms, histories)
        except ValueError as error:
            stats["errors"] += 1
            if len(stats["error_examples"]) < 10:
                stats["error_examples"].append(
                    {"time_ms": time_ms, "message_id": f"0x{message_id:04x}", "error": str(error)}
                )
            histories.clear()
            continue
        stats["updates"] += updates
        stats["samples"] += len(samples)
        for sample in samples:
            sample["stream_offset"] = payload_start
            stats["direction_float_samples"] += sample["direction_floats"] is not None
            stats["direction_history_samples"] += (
                sample["direction_history_floats"] is not None
            )
            stats["direction_u16_samples"] += sample["direction_u16"] is not None
            stats["point4_samples"] += sample["point4_floats"] is not None
            stats["turret_state_records"] += len(sample["turret_states"])
            tracks[sample["uid"]].append(sample)
    stats["uids"] = len(tracks)
    return {
        "format": "ptype-4 F073/F074 ground sync",
        "direction_semantics": (
            "u16 first direction field is an estimated hull yaw calibrated to "
            "map bearing; float variant and turret state remain raw"
        ),
        "stats": stats,
        "tracks": dict(tracks),
    }


def _map_ground_track_identities(
    tracks: dict[int, list[dict[str, Any]]],
    candidate_samples: list[dict[str, Any]],
    eid_attribution_history: dict[int, list[tuple[int, int, str]]],
    player_names_by_slot: dict[int, str] | None = None,
    vehicle_activation_events: list[dict[str, Any]] | None = None,
    entity_death_offsets: dict[int, list[tuple[int, int, str]]] | None = None,
    owner_death_offsets: dict[tuple[int, str], list[int]] | None = None,
    event_attributed_mappings: set[tuple[int, int, int, str]] | None = None,
    initial_spawn_mappings: set[tuple[int, int, int, str]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    mappings: dict[str, list[dict[str, Any]]] = {}
    candidates_by_entity: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for sample in candidate_samples:
        if (
            sample["player_slot"] is not None
            and sample["vehicle"]
            and sample["elapsed_seconds"] is not None
        ):
            candidates_by_entity[sample["entity_id"]].append(sample)

    history_by_entity = {
        entity_id: sorted(history, key=lambda entry: entry[0])
        for entity_id, history in eid_attribution_history.items()
    }
    deaths_by_entity = entity_death_offsets or {}
    deaths_by_owner = {
        owner: sorted(set(offsets))
        for owner, offsets in (owner_death_offsets or {}).items()
    }

    def death_offsets_for_identity(
        entity_id: int,
        player_slot: int,
        vehicle: str,
    ) -> list[int]:
        offsets = [
            death_offset
            for death_offset, death_slot, death_vehicle
            in deaths_by_entity.get(entity_id, [])
            if death_slot == player_slot and death_vehicle == vehicle
        ]
        offsets.extend(deaths_by_owner.get((player_slot, vehicle), []))
        return sorted(set(offsets))

    def death_offset_for_mapping(
        entity_id: int,
        mapping_offset: int,
        next_mapping_offset: int | None,
        player_slot: int,
        vehicle: str,
    ) -> int | None:
        return next(
            (
                death_offset
                for death_offset in death_offsets_for_identity(
                    entity_id, player_slot, vehicle
                )
                if mapping_offset <= death_offset
                and (
                    next_mapping_offset is None
                    or death_offset < next_mapping_offset
                )
            ),
            None,
        )

    backfilled_initial_mappings: set[tuple[int, int, int, str]] = set()
    if initial_spawn_mappings and event_attributed_mappings:
        for initial_mapping in initial_spawn_mappings:
            entity_id, initial_offset, player_slot, initial_vehicle = (
                initial_mapping
            )
            history = history_by_entity.get(entity_id, [])
            initial_entry = (initial_offset, player_slot, initial_vehicle)
            if initial_entry not in history:
                continue
            later_entries = [
                entry for entry in history if entry[0] > initial_offset
            ]
            if not later_entries:
                continue
            event_offset, event_slot, event_vehicle = later_entries[0]
            event_mapping = (
                entity_id,
                event_offset,
                event_slot,
                event_vehicle,
            )
            if (
                event_slot != player_slot
                or event_vehicle == initial_vehicle
                or event_mapping not in event_attributed_mappings
            ):
                continue
            if any(
                initial_offset < death_offset <= event_offset
                for death_offset in death_offsets_for_identity(
                    entity_id, player_slot, initial_vehicle
                )
            ):
                continue
            if any(
                activation["player_slot"] == player_slot
                and activation["vehicle"] == initial_vehicle
                and activation["offset"] <= event_offset
                for activation in (vehicle_activation_events or [])
            ):
                continue

            track = tracks.get(entity_id - _GROUND_UID_LIMIT, [])
            ordered_track = sorted(
                track, key=lambda sample: sample["stream_offset"]
            )
            before_event = [
                sample
                for sample in ordered_track
                if sample["stream_offset"] < event_offset
            ]
            after_event = [
                sample
                for sample in ordered_track
                if sample["stream_offset"] >= event_offset
            ]
            if not before_event or not after_event:
                continue
            before = before_event[-1]
            after = after_event[0]
            bracket_ms = after["time_ms"] - before["time_ms"]
            bracket_distance = math.hypot(
                after["position"]["x"] - before["position"]["x"],
                after["position"]["z"] - before["position"]["z"],
            )
            if (
                not 0 <= bracket_ms <= _INITIAL_OWNER_EVENT_BRACKET_MAX_MS
                or bracket_distance
                > _INITIAL_OWNER_EVENT_BRACKET_MAX_DISTANCE_M
            ):
                continue

            continuous_prefix = [
                sample
                for sample in ordered_track
                if sample["stream_offset"] <= after["stream_offset"]
            ]
            if any(
                current["time_ms"] - previous["time_ms"]
                >= _IDENTITY_TRACK_GAP_MS
                for previous, current in zip(
                    continuous_prefix, continuous_prefix[1:]
                )
            ):
                continue

            history[history.index(initial_entry)] = (
                initial_offset,
                player_slot,
                event_vehicle,
            )
            backfilled_initial_mappings.add(
                (entity_id, initial_offset, player_slot, event_vehicle)
            )

    activation_candidates: dict[int, set[tuple[int, int, int, str]]] = defaultdict(set)
    mapping_activation_candidates: dict[
        tuple[int, int, int, str], set[int]
    ] = defaultdict(set)
    candidate_backfills: dict[tuple[int, tuple[int, int, int, str]], bool] = {}
    for activation_index, activation in enumerate(vehicle_activation_events or []):
        for entity_id, history in history_by_entity.items():
            track = tracks.get(entity_id - 2048)
            if not track:
                continue
            for history_index, (entry_offset, player_slot, vehicle) in enumerate(
                history
            ):
                if (
                    player_slot != activation["player_slot"]
                    or vehicle != activation["vehicle"]
                ):
                    continue
                mapping_key = (entity_id, entry_offset, player_slot, vehicle)
                next_entry_offset = (
                    history[history_index + 1][0]
                    if history_index + 1 < len(history)
                    else None
                )
                death_offset = death_offset_for_mapping(
                    entity_id,
                    entry_offset,
                    next_entry_offset,
                    player_slot,
                    vehicle,
                )
                previous_death_offset = max(
                    (
                        death_offset
                        for death_offset in death_offsets_for_identity(
                            entity_id, player_slot, vehicle
                        )
                        if death_offset < entry_offset
                    ),
                    default=None,
                )
                segment_samples = [
                    sample
                    for sample in track
                    if (
                        (
                            history_index == 0
                            and (
                                previous_death_offset is None
                                or sample["stream_offset"] > previous_death_offset
                            )
                        )
                        or (
                            history_index > 0
                            and sample["stream_offset"] >= entry_offset
                        )
                    )
                    and (
                        next_entry_offset is None
                        or sample["stream_offset"] < next_entry_offset
                    )
                    and (
                        death_offset is None
                        or sample["stream_offset"] < death_offset
                    )
                ]
                if not segment_samples:
                    continue
                first_sample = min(
                    segment_samples, key=lambda sample: sample["time_ms"]
                )
                if history_index == 0:
                    can_be_backfilled = (
                        activation["offset"]
                        < first_sample["stream_offset"]
                        < entry_offset
                    )
                    is_already_attributed = entry_offset <= first_sample[
                        "stream_offset"
                    ]
                else:
                    can_be_backfilled = False
                    is_already_attributed = True

                sample_delay_ms = (
                    first_sample["time_ms"] - activation["time_ms"]
                )
                if (
                    not 0 <= sample_delay_ms
                    <= _ACTIVATION_FIRST_SAMPLE_WINDOW_MS
                    or not is_already_attributed and not can_be_backfilled
                ):
                    continue

                activation_candidates[activation_index].add(mapping_key)
                mapping_activation_candidates[mapping_key].add(activation_index)
                candidate_backfills[(activation_index, mapping_key)] = (
                    can_be_backfilled
                )

    activation_aligned_mappings: set[tuple[int, int, int, str]] = set()
    activation_times_by_mapping: dict[tuple[int, int, int, str], int] = {}
    for activation_index, mapping_keys in activation_candidates.items():
        if len(mapping_keys) != 1:
            continue
        mapping_key = next(iter(mapping_keys))
        if len(mapping_activation_candidates[mapping_key]) != 1:
            continue
        entity_id, _, player_slot, vehicle = mapping_key
        activation = vehicle_activation_events[activation_index]
        if candidate_backfills[(activation_index, mapping_key)]:
            history_by_entity[entity_id].append(
                (
                    activation["offset"],
                    player_slot,
                    vehicle,
                )
            )
            history_by_entity[entity_id].sort(key=lambda entry: entry[0])
            mapping_key = (
                entity_id,
                activation["offset"],
                player_slot,
                vehicle,
            )
        activation_aligned_mappings.add(mapping_key)
        activation_times_by_mapping[mapping_key] = activation["time_ms"]

    for uid, track in tracks.items():
        entity_id = uid + 2048
        history = history_by_entity.get(entity_id, [])
        if not history:
            continue

        history_offsets = [entry[0] for entry in history]
        assigned_samples: list[
            tuple[dict[str, Any], dict[str, Any], int | None]
        ] = []
        for sample in track:
            history_index = bisect.bisect_right(
                history_offsets, sample["stream_offset"]
            ) - 1
            if history_index < 0:
                continue
            mapping_offset, player_slot, vehicle = history[history_index]
            if not vehicle:
                continue
            next_mapping_offset = (
                history_offsets[history_index + 1]
                if history_index + 1 < len(history_offsets)
                else None
            )
            death_offset = death_offset_for_mapping(
                entity_id,
                mapping_offset,
                next_mapping_offset,
                player_slot,
                vehicle,
            )
            if (
                death_offset is not None
                and sample["stream_offset"] >= death_offset
            ):
                sample["identity"] = {
                    "entity_id": entity_id,
                    "attribution_status": "post_death",
                    "destruction_offset": death_offset,
                    "candidate_player_slot": player_slot,
                    "candidate_vehicle": vehicle,
                }
                continue

            identity: dict[str, Any] = {
                "entity_id": entity_id,
                "player_slot": player_slot,
                "vehicle": vehicle,
                "life_start_offset": mapping_offset,
            }
            mapping_key = (entity_id, mapping_offset, player_slot, vehicle)
            if (
                mapping_key in activation_aligned_mappings
            ):
                identity["mapping_basis"] = "activation-aligned"
                identity["spawn_time_ms"] = activation_times_by_mapping[
                    mapping_key
                ]
            if (
                entity_id,
                mapping_offset,
                player_slot,
                vehicle,
            ) in backfilled_initial_mappings:
                identity["mapping_basis"] = "kill-event-backfilled"
            elif event_attributed_mappings is not None and (
                entity_id,
                mapping_offset,
                player_slot,
                vehicle,
            ) in event_attributed_mappings:
                identity["mapping_basis"] = "kill-event-attributed"
            if player_names_by_slot and player_slot in player_names_by_slot:
                identity["player_name"] = player_names_by_slot[player_slot]
            last_death_offset = max(
                (
                    death_offset
                    for death_offset in death_offsets_for_identity(
                        entity_id, player_slot, vehicle
                    )
                    if death_offset <= sample["stream_offset"]
                ),
                default=None,
            )
            assigned_samples.append((sample, identity, last_death_offset))

        assigned_samples.sort(key=lambda item: item[0]["time_ms"])
        groups: list[
            list[tuple[dict[str, Any], dict[str, Any], int | None]]
        ] = []
        for item in assigned_samples:
            sample, identity, life_boundary = item
            identity_key = (
                identity["player_slot"],
                identity["vehicle"],
                life_boundary,
            )
            previous = groups[-1][-1] if groups else None
            previous_key = (
                (
                    previous[1]["player_slot"],
                    previous[1]["vehicle"],
                    previous[2],
                )
                if previous is not None
                else None
            )
            if (
                previous is None
                or identity_key != previous_key
                or sample["time_ms"] - previous[0]["time_ms"]
                >= _IDENTITY_TRACK_GAP_MS
            ):
                groups.append([item])
            else:
                groups[-1].append(item)

        identity_windows = []
        for group in groups:
            group_samples = [sample for sample, _, _ in group]
            identity = group[0][1].copy()
            group_mapping_bases = {
                sample_identity.get("mapping_basis")
                for _, sample_identity, _ in group
            }
            if "kill-event-backfilled" in group_mapping_bases:
                identity["mapping_basis"] = "kill-event-backfilled"
            elif "activation-aligned" in group_mapping_bases:
                identity["mapping_basis"] = "activation-aligned"
            elif "kill-event-attributed" in group_mapping_bases:
                identity["mapping_basis"] = "kill-event-attributed"
            start_ms = group_samples[0]["time_ms"]
            end_ms = group_samples[-1]["time_ms"]
            group_times = [sample["time_ms"] for sample in group_samples]
            aligned_errors = []
            accepted_errors = []
            for candidate in candidates_by_entity.get(entity_id, []):
                if (
                    candidate["player_slot"] != identity["player_slot"]
                    or candidate["vehicle"] != identity["vehicle"]
                ):
                    continue
                candidate_time = round(candidate["elapsed_seconds"] * 1000)
                if not start_ms <= candidate_time <= end_ms:
                    continue
                index = bisect.bisect_left(group_times, candidate_time)
                nearby = group_samples[
                    max(0, index - 1) : min(len(group_samples), index + 1)
                ]
                if not nearby:
                    continue
                nearest = min(
                    nearby, key=lambda point: abs(point["time_ms"] - candidate_time)
                )
                if abs(nearest["time_ms"] - candidate_time) > 100:
                    continue
                candidate_position = candidate["position"]
                ground_position = nearest["position"]
                error = math.hypot(
                    candidate_position["x"] - ground_position["x"],
                    candidate_position["z"] - ground_position["z"],
                )
                aligned_errors.append(error)
                if error <= 10:
                    accepted_errors.append(error)

            if (
                len(aligned_errors) >= 3
                and statistics.median(aligned_errors) > 3
            ):
                continue
            median_error = (
                statistics.median(accepted_errors) if accepted_errors else None
            )
            confidence = (
                "corroborated"
                if len(accepted_errors) >= 3
                and median_error is not None
                and median_error <= 3
                else "inferred"
            )
            identity["mapping_confidence"] = confidence
            for sample in group_samples:
                sample["identity"] = identity.copy()
            identity_windows.append(
                {
                    **identity,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "matched_candidate_samples": len(accepted_errors),
                    "median_horizontal_error_m": (
                        round(median_error, 3) if median_error is not None else None
                    ),
                    "ground_samples": len(group_samples),
                }
            )
        if identity_windows:
            mappings[str(uid)] = identity_windows
    return mappings


def _exclude_overlapping_unaligned_windows(
    tracks: dict[int, list[dict[str, Any]]],
    identity_windows: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    trusted_windows = [
        (uid_text, window)
        for uid_text, windows in identity_windows.items()
        for window in windows
        if window.get("mapping_basis")
        in {
            "activation-aligned",
            "kill-event-attributed",
            "kill-event-backfilled",
        }
    ]
    ambiguous_windows = []

    for uid_text, windows in list(identity_windows.items()):
        uid = int(uid_text)
        retained_windows = []
        transition_links: dict[int, dict[str, str]] = {}
        ordered_windows = sorted(windows, key=lambda window: window["start_ms"])
        for window in ordered_windows:
            preceding_vehicle_window = max(
                (
                    candidate
                    for candidate in ordered_windows
                    if candidate["entity_id"] == window["entity_id"]
                    and candidate["player_slot"] == window["player_slot"]
                    and candidate["vehicle"] != window["vehicle"]
                    and candidate["end_ms"] < window["start_ms"]
                    and window["start_ms"] - candidate["end_ms"]
                    <= _IDENTITY_TRACK_GAP_MS
                ),
                key=lambda candidate: candidate["end_ms"],
                default=None,
            )
            if preceding_vehicle_window is None:
                continue
            preceding_is_trusted = preceding_vehicle_window.get(
                "mapping_basis"
            ) in {
                "activation-aligned",
                "kill-event-attributed",
                "kill-event-backfilled",
            }
            current_is_trusted = window.get("mapping_basis") in {
                "activation-aligned",
                "kill-event-attributed",
                "kill-event-backfilled",
            }
            if preceding_is_trusted and current_is_trusted:
                continue
            if current_is_trusted:
                transition_links.setdefault(id(preceding_vehicle_window), {})[
                    "next_vehicle"
                ] = window["vehicle"]
            else:
                transition_links.setdefault(id(window), {})[
                    "previous_vehicle"
                ] = preceding_vehicle_window["vehicle"]
                if not preceding_is_trusted:
                    transition_links.setdefault(id(preceding_vehicle_window), {})[
                        "next_vehicle"
                    ] = window["vehicle"]

        for window in windows:
            if window.get("mapping_basis") in {
                "activation-aligned",
                "kill-event-attributed",
                "kill-event-backfilled",
            }:
                retained_windows.append(window)
                continue
            conflicting_anchor = next(
                (
                    trusted_window
                    for trusted_uid, trusted_window in trusted_windows
                    if trusted_uid != uid_text
                    and window["player_slot"] == trusted_window["player_slot"]
                    and window["vehicle"] == trusted_window["vehicle"]
                    and trusted_window["start_ms"]
                    <= window["start_ms"]
                    <= trusted_window["end_ms"]
                ),
                None,
            )
            transition_link = transition_links.get(id(window), {})
            if conflicting_anchor is None and not transition_link:
                retained_windows.append(window)
                continue

            reason = "same_uid_vehicle_change_without_activation"
            if conflicting_anchor is not None:
                reason = (
                    "overlaps_activation_aligned_same_vehicle"
                    if conflicting_anchor.get("mapping_basis")
                    == "activation-aligned"
                    else "overlaps_kill_event_attributed_same_vehicle"
                )
            ambiguous_window = {
                "uid": uid,
                "entity_id": window["entity_id"],
                "player_slot": window["player_slot"],
                "vehicle": window["vehicle"],
                "start_ms": window["start_ms"],
                "end_ms": window["end_ms"],
                "ground_samples": window["ground_samples"],
                "reason": reason,
                **transition_link,
            }
            ambiguous_windows.append(ambiguous_window)
            for sample in tracks.get(uid, []):
                identity = sample.get("identity", {})
                if (
                    window["start_ms"] <= sample["time_ms"] <= window["end_ms"]
                    and identity.get("entity_id") == window["entity_id"]
                    and identity.get("player_slot") == window["player_slot"]
                    and identity.get("vehicle") == window["vehicle"]
                ):
                    sample["identity"] = {
                        "entity_id": window["entity_id"],
                        "attribution_status": "ambiguous",
                        "ambiguity_reason": reason,
                        "candidate_player_slot": window["player_slot"],
                        "candidate_vehicle": window["vehicle"],
                    }

        if retained_windows:
            identity_windows[uid_text] = retained_windows
        else:
            del identity_windows[uid_text]

    return ambiguous_windows


def extract_movement_data(
    replay_path: Path,
    *,
    players: list[Player] | None = None,
    replay_start_time: datetime | None = None,
) -> dict[str, Any]:
    decoder = ReplayStreamDecoderService()
    stream_data, schema = decoder._decompress_stream_with_schema(replay_path.read_bytes())
    tick_offsets = decoder._parse_tick_boundaries(stream_data)

    player_names_by_slot: dict[int, str] = {}
    slot_initial_vehicles: dict[int, str] = {}
    decode_options: dict[str, Any] = {}
    if players is not None:
        players_by_slot = {
            player.slot: player for player in players if player.slot is not None
        }
        player_names_by_slot = {
            slot: player.username
            for slot, player in players_by_slot.items()
            if player.username
        }
        slot_deaths = {
            slot: player.deaths.total for slot, player in players_by_slot.items()
        }
        slot_air_kill_caps = {
            slot: player.kills.air + player.kills.ai_air + player.kills.team
            for slot, player in players_by_slot.items()
        }
        slot_kill_caps = {
            slot: player.kills.total_kills + player.kills.team
            for slot, player in players_by_slot.items()
        }
        slot_vehicle_death_caps: dict[int, dict[str, int]] = {}
        for slot, player in players_by_slot.items():
            vehicle_caps: dict[str, int] = {}
            for death in player.deaths.vehicles:
                vehicle = death.victim_vehicle
                if vehicle:
                    vehicle_caps[vehicle] = vehicle_caps.get(vehicle, 0) + 1
            if vehicle_caps:
                slot_vehicle_death_caps[slot] = vehicle_caps
        slot_teams = {
            slot: player.team
            for slot, player in players_by_slot.items()
            if player.team is not None
        }
        slot_initial_vehicles = {
            slot: player.lineup[0]
            for slot, player in players_by_slot.items()
            if player.lineup
        }
        decode_options = {
            "slot_deaths": slot_deaths,
            "slot_vehicle_death_caps": slot_vehicle_death_caps,
            "slot_air_kill_caps": slot_air_kill_caps,
            "slot_kill_caps": slot_kill_caps,
            "slot_teams": slot_teams,
            "slot_initial_vehicles": slot_initial_vehicles,
        }

    state = decoder_module._StreamParseState(
        schema_strategy=schema,
        tick_offsets=tick_offsets,
        vehicle_activation_events=decoder._parse_vehicle_activation_events(stream_data),
    )
    decoder._iterate_stream(stream_data, state)
    decoded = decoder.decode_stream(
        stream_data,
        schema_strategy=schema,
        **decode_options,
    )

    event_details = list(zip(state.kill_events, decoded.kill_details))
    details_aligned = (
        len(state.kill_events) == len(decoded.kill_details)
        and all(
            event.slot == detail.killer_slot
            and event.vehicle_name == detail.killer_vehicle
            and event.tick_idx == detail.tick_idx
            for event, detail in event_details
        )
    )
    entity_death_offsets: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
    if details_aligned:
        for event, detail in event_details:
            if (
                detail.victim_slot is not None
                and detail.victim_vehicle
                and detail.victim_death_counted
            ):
                entity_death_offsets[event.victim_entity_id].append(
                    (event.offset, detail.victim_slot, detail.victim_vehicle)
                )

    owner_death_offsets: dict[tuple[int, str], list[int]] = defaultdict(list)
    if players is not None and replay_start_time is not None:
        for player in players:
            if player.slot is None:
                continue
            for death in player.deaths.vehicles:
                if not death.victim_vehicle or death.time_utc is None:
                    continue
                elapsed_ms = round(
                    (death.time_utc - replay_start_time).total_seconds() * 1000
                )
                if elapsed_ms < 0:
                    continue
                tick_index = bisect.bisect_left(decoded.tick_game_times, elapsed_ms)
                candidate_indexes = [
                    index
                    for index in (tick_index - 1, tick_index)
                    if 0 <= index < len(decoded.tick_game_times)
                ]
                if not candidate_indexes:
                    continue
                closest_tick = min(
                    candidate_indexes,
                    key=lambda index: abs(decoded.tick_game_times[index] - elapsed_ms),
                )
                if (
                    abs(decoded.tick_game_times[closest_tick] - elapsed_ms)
                    > _DEATH_TIME_TICK_TOLERANCE_MS
                    or closest_tick >= len(state.tick_offsets)
                ):
                    continue
                owner_death_offsets[(player.slot, death.victim_vehicle)].append(
                    state.tick_offsets[closest_tick]
                )

    identities: dict[int, set[tuple[int, str]]] = defaultdict(set)
    for event, detail in event_details:
        identities[event.killer_entity_id].add((event.slot, event.vehicle_name))
        if details_aligned and detail.victim_slot is not None and detail.victim_vehicle:
            identities[event.victim_entity_id].add(
                (detail.victim_slot, detail.victim_vehicle)
            )

    samples: list[dict[str, Any]] = []
    skipped_records = 0
    invalid_entity_ids = 0
    search_offset = 0
    while True:
        offset = stream_data.find(_POSITION_MARKER, search_offset)
        if offset < 0:
            break
        search_offset = offset + len(_POSITION_MARKER)

        if offset + _POSITION_RECORD_SIZE > len(stream_data):
            skipped_records += 1
            continue

        x, y, z = struct.unpack_from("<3f", stream_data, offset + 8)
        if not all(math.isfinite(value) for value in (x, y, z)):
            skipped_records += 1
            continue

        encoded_entity_id = struct.unpack_from("<H", stream_data, offset + 32)[0]
        if encoded_entity_id > 0xFFFF - 2048:
            invalid_entity_ids += 1
            skipped_records += 1
            continue
        entity_id = encoded_entity_id + 2048
        owner_history = decoded.eid_attribution_history.get(entity_id, [])
        owner = next(
            (
                (owner_slot, owner_vehicle)
                for owner_offset, owner_slot, owner_vehicle in reversed(owner_history)
                if owner_offset <= offset
            ),
            None,
        )
        tick_index = bisect.bisect_right(tick_offsets, offset) - 1
        elapsed_seconds = None
        if 0 <= tick_index < len(decoded.tick_game_times):
            elapsed_seconds = decoded.tick_game_times[tick_index] / 1000

        entity_identities = identities.get(entity_id, set())
        player_slot = vehicle = None
        if owner is not None:
            player_slot, vehicle = owner
        elif len(entity_identities) == 1:
            player_slot, vehicle = next(iter(entity_identities))
        player_name = (
            player_names_by_slot.get(player_slot)
            if player_names_by_slot is not None and player_slot is not None
            else None
        )

        samples.append(
            {
                "tick_index": tick_index if tick_index >= 0 else None,
                "elapsed_seconds": elapsed_seconds,
                "stream_offset": offset,
                "entity_id": entity_id,
                "position": {"x": round(x, 3), "y": round(y, 3), "z": round(z, 3)},
                "player_slot": player_slot,
                "player_name": player_name,
                "vehicle": vehicle,
            }
        )

    entity_ids = {sample["entity_id"] for sample in samples}
    mapped_samples = sum(sample["player_slot"] is not None for sample in samples)
    ambiguous_samples = sum(
        sample["player_slot"] is None
        and len(identities.get(sample["entity_id"], set())) > 1
        for sample in samples
    )
    ground_sync = _parse_ground_sync(stream_data)
    activation_events = []
    for event in state.vehicle_activation_events:
        tick_index = bisect.bisect_right(tick_offsets, event.offset) - 1
        if 0 <= tick_index < len(decoded.tick_game_times):
            activation_events.append(
                {
                    "offset": event.offset,
                    "time_ms": decoded.tick_game_times[tick_index],
                    "player_slot": event.slot,
                    "vehicle": event.vehicle_name,
                }
            )
    first_tick_offset = state.tick_offsets[0] if state.tick_offsets else 0
    initial_spawn_mappings = {
        (entity_id, entry_offset, player_slot, vehicle)
        for entity_id, history in decoded.eid_attribution_history.items()
        for entry_offset, player_slot, vehicle in history
        if entry_offset == first_tick_offset
        and slot_initial_vehicles.get(player_slot) == vehicle
    }
    ground_sync["identity_windows"] = _map_ground_track_identities(
        ground_sync["tracks"],
        samples,
        decoded.eid_attribution_history,
        player_names_by_slot,
        vehicle_activation_events=activation_events,
        entity_death_offsets=dict(entity_death_offsets),
        owner_death_offsets=dict(owner_death_offsets),
        event_attributed_mappings={
            (
                event.killer_entity_id,
                event.offset,
                event.slot,
                event.vehicle_name,
            )
            for event in state.kill_events
        },
        initial_spawn_mappings=initial_spawn_mappings,
    )
    ground_sync["ambiguous_identity_windows"] = (
        _exclude_overlapping_unaligned_windows(
            ground_sync["tracks"], ground_sync["identity_windows"]
        )
    )
    ground_sync["stats"]["identity_mapped_uids"] = len(
        ground_sync["identity_windows"]
    )
    ground_sync["stats"]["identity_windows"] = sum(
        len(windows) for windows in ground_sync["identity_windows"].values()
    )
    ground_sync["stats"]["identity_mapped_samples"] = sum(
        window["ground_samples"]
        for windows in ground_sync["identity_windows"].values()
        for window in windows
    )
    ground_sync["stats"]["ambiguous_identity_windows"] = len(
        ground_sync["ambiguous_identity_windows"]
    )
    ground_sync["stats"]["ambiguous_identity_samples"] = sum(
        window["ground_samples"]
        for window in ground_sync["ambiguous_identity_windows"]
    )
    ground_sync["stats"]["post_death_identity_samples"] = sum(
        sample.get("identity", {}).get("attribution_status") == "post_death"
        for track in ground_sync["tracks"].values()
        for sample in track
    )
    return {
        "source_file": replay_path.name,
        "codec": schema.name,
        "kill_details_aligned": details_aligned,
        "sample_count": len(samples),
        "entity_count": len(entity_ids),
        "mapped_sample_count": mapped_samples,
        "ambiguous_sample_count": ambiguous_samples,
        "unmapped_sample_count": len(samples) - mapped_samples - ambiguous_samples,
        "skipped_record_count": skipped_records,
        "invalid_entity_id_count": invalid_entity_ids,
        "samples": samples,
        "ground_sync": ground_sync,
    }
