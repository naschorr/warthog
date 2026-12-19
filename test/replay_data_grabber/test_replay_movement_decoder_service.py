import math
import struct
from pathlib import Path

from src.replay_data_grabber.services.replay_movement_decoder_service import (
    _decode_ground_rle,
    _exclude_overlapping_unaligned_windows,
    extract_movement_data,
    _map_ground_track_identities,
    _parse_ground_sync,
)
from src.replay_data_grabber.models import Replay
from src.replay_data_grabber.services.replay_stream_decoder_service import (
    ReplayStreamDecoderService,
    _ZSTANDARD_REPLAY_SCHEMA,
)


class _BitWriter:
    def __init__(self) -> None:
        self.bits: list[int] = []

    def write_bits(self, value: int, count: int) -> None:
        self.bits.extend((value >> shift) & 1 for shift in range(count - 1, -1, -1))

    def write_bytes(self, data: bytes) -> None:
        for value in data:
            self.write_bits(value, 8)

    def align(self) -> None:
        self.bits.extend([0] * (-len(self.bits) % 8))

    def to_bytes(self) -> bytes:
        self.align()
        result = bytearray(len(self.bits) // 8)
        for index, bit in enumerate(self.bits):
            result[index // 8] |= bit << (7 - index % 8)
        return bytes(result)


def _varint(value: int) -> bytes:
    result = bytearray()
    while value >= 0x80:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)


def _frame(packet_type: int, payload: bytes) -> bytes:
    body = bytes([packet_type, 0]) + struct.pack("<I", 2500) + payload
    return bytes([0x80 | len(body)]) + body


def _ground_packet(
    *,
    point4_floats: tuple[float, float, float, float] | None = None,
    turret_words: tuple[int, int] | None = None,
    direction_u16: tuple[int, int, int] = (0x1234, 0x5678, 0x9ABC),
) -> bytes:
    position = _BitWriter()
    position.write_bytes(b"\x00")
    position.write_bits(1, 1)
    for angle in direction_u16:
        position.write_bytes(angle.to_bytes(2, "little"))
    position.write_bits(0, 1)
    position.write_bits(1, 1)
    position.write_bytes(struct.pack("<3f", 12.5, 15.0, -8.0))
    packed_position = position.to_bytes()

    body = _BitWriter()
    body.write_bytes(struct.pack("<HHIH", 4, 5, 123, 1))
    body.write_bits(1, 1)
    body.write_bits(0, 1)
    body.write_bits(0, 1)
    body.write_bits(0, 1)
    body.write_bits(0, 1)
    body.write_bits(0, 1)
    body.write_bits(0, 1)
    body.write_bytes(bytes([1 if turret_words is not None else 0]))
    body.write_bits(1, 1)
    body.write_bits(1, 1)
    body.write_bits(0, 5)
    body.write_bits(1, 8)
    body.write_bits(0, 5)
    body.write_bytes(_varint(len(packed_position)))
    body.align()
    body.write_bytes(packed_position)
    body.write_bits(1 if point4_floats is not None else 0, 1)
    if point4_floats is not None:
        body.write_bytes(struct.pack("<4f", *point4_floats))
    body.write_bits(1 if turret_words is not None else 0, 1)
    if turret_words is not None:
        body.write_bits(1, 1)
        body.write_bytes(b"\x02")
        body.write_bytes(struct.pack("<2I", *turret_words))
        body.write_bytes(b"\x00")
    body.write_bits(0, 1)
    body_data = body.to_bytes()

    payload = b"\x02\x58\x73\xf0" + _varint(len(body_data) * 8) + body_data
    packet_body = b"\x04\x00" + struct.pack("<I", 2500) + payload
    return bytes([0x80 | len(packet_body)]) + packet_body


def test_ground_sync_decodes_position_and_preserves_direction_fields() -> None:
    result = _parse_ground_sync(_ground_packet())

    assert result["stats"]["errors"] == 0
    assert result["stats"]["packets"] == 1
    assert result["stats"]["samples"] == 1
    sample = result["tracks"][4][0]
    assert sample["time_ms"] == 2500
    assert sample["position"] == {"x": 12.5, "height": 15.0, "z": -8.0}
    assert sample["direction_u16"] == [0x1234, 0x5678, 0x9ABC]
    assert sample["hull_heading_degrees"] == 115.598
    assert sample["direction_floats"] is None
    assert sample["point4_floats"] is None
    assert sample["turret_states"] == []


def test_ground_sync_wraps_hull_heading_at_north() -> None:
    result = _parse_ground_sync(
        _ground_packet(direction_u16=(0xFFFF, 0, 0))
    )

    assert result["tracks"][4][0]["hull_heading_degrees"] == 89.995


def test_ground_delta_rle_decodes_a_literal_and_zero_run() -> None:
    assert _decode_ground_rle(bytes([0x06, 222])) == b"\x01"


def test_ground_track_identity_is_corroborated_by_position_cross_checks() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": x, "z": 20.0},
        }
        for time_ms, stream_offset, x in (
            (1000, 100, 10.0),
            (1100, 110, 11.0),
            (1200, 120, 12.0),
        )
    ]
    candidates = [
        {
            "entity_id": 2052,
            "player_slot": 2,
            "elapsed_seconds": time_ms / 1000,
            "position": {"x": x + 0.1, "z": 20.0},
            "vehicle": "test_tank",
        }
        for time_ms, x in ((1000, 10.0), (1100, 11.0), (1200, 12.0))
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        candidates,
        {2052: [(100, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
    )

    window = mappings["4"][0]
    assert window["entity_id"] == 2052
    assert window["player_slot"] == 2
    assert window["player_name"] == "Ranol"
    assert window["vehicle"] == "test_tank"
    assert window["matched_candidate_samples"] == 3
    assert window["mapping_confidence"] == "corroborated"
    assert track[0]["identity"]["player_name"] == "Ranol"


def test_ground_track_identity_uses_eid_history_without_sparse_positions() -> None:
    track = [
        {
            "time_ms": 1000,
            "stream_offset": 100,
            "position": {"x": 10.0, "z": 20.0},
        },
        {
            "time_ms": 1100,
            "stream_offset": 110,
            "position": {"x": 11.0, "z": 20.0},
        },
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
    )

    window = mappings["4"][0]
    assert window["player_name"] == "Ranol"
    assert window["vehicle"] == "test_tank"
    assert window["mapping_confidence"] == "inferred"
    assert all(sample["identity"]["player_slot"] == 2 for sample in track)


def test_ground_track_identity_stops_at_death_and_splits_a_reused_eid_life() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 20.0},
        }
        for time_ms, stream_offset in (
            (1000, 100),
            (1100, 110),
            (1200, 120),
            (1300, 130),
            (1400, 140),
            (1500, 150),
        )
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "test_tank"), (140, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
        entity_death_offsets={2052: [(120, 2, "test_tank")]},
    )

    assert [
        (window["start_ms"], window["end_ms"])
        for window in mappings["4"]
    ] == [(1000, 1100), (1400, 1500)]
    assert track[2]["identity"] == {
        "entity_id": 2052,
        "attribution_status": "post_death",
        "destruction_offset": 120,
        "candidate_player_slot": 2,
        "candidate_vehicle": "test_tank",
    }
    assert track[3]["identity"] == track[2]["identity"]
    assert track[4]["identity"]["player_slot"] == 2


def test_ground_track_identity_uses_owner_death_offsets() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 20.0},
        }
        for time_ms, stream_offset in (
            (1000, 100),
            (1100, 110),
            (1200, 120),
            (1300, 130),
        )
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
        owner_death_offsets={(2, "test_tank"): [120]},
    )

    assert [
        (window["start_ms"], window["end_ms"])
        for window in mappings["4"]
    ] == [(1000, 1100)]
    assert track[2]["identity"]["attribution_status"] == "post_death"
    assert track[2]["identity"]["destruction_offset"] == 120


def test_ground_track_identity_ignores_another_owners_eid_death() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 20.0},
        }
        for time_ms, stream_offset in ((1000, 100), (1100, 110), (1200, 120))
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "test_tank")]},
        entity_death_offsets={2052: [(110, 3, "other_tank")]},
    )

    assert [
        (window["start_ms"], window["end_ms"])
        for window in mappings["4"]
    ] == [(1000, 1200)]
    assert all(sample["identity"]["player_slot"] == 2 for sample in track)


def test_ground_track_identity_backfills_unique_activation_aligned_samples() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 20.0},
        }
        for time_ms, stream_offset in ((1000, 100), (1100, 110), (1200, 120))
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(130, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
        vehicle_activation_events=[
            {
                "offset": 90,
                "time_ms": 900,
                "player_slot": 2,
                "vehicle": "test_tank",
            }
        ],
    )

    window = mappings["4"][0]
    assert window["start_ms"] == 1000
    assert window["mapping_basis"] == "activation-aligned"
    assert window["spawn_time_ms"] == 900
    assert window["life_start_offset"] == 90
    assert window["mapping_confidence"] == "inferred"
    assert all(
        sample["identity"]["mapping_basis"] == "activation-aligned"
        for sample in track
    )


def test_ground_track_identity_marks_an_already_attributed_activation_track() -> None:
    track = [
        {
            "time_ms": 1000,
            "stream_offset": 100,
            "position": {"x": 1.0, "z": 2.0},
        }
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(80, 2, "test_tank")]},
        player_names_by_slot={2: "Ranol"},
        vehicle_activation_events=[
            {
                "offset": 110,
                "time_ms": 900,
                "player_slot": 2,
                "vehicle": "test_tank",
            }
        ],
    )

    assert mappings["4"][0]["mapping_basis"] == "activation-aligned"
    assert track[0]["identity"]["mapping_basis"] == "activation-aligned"


def test_ground_track_identity_does_not_backfill_across_a_prior_owner() -> None:
    track = [
        {
            "time_ms": 1000,
            "stream_offset": 100,
            "position": {"x": 10.0, "z": 20.0},
        },
        {
            "time_ms": 1300,
            "stream_offset": 130,
            "position": {"x": 13.0, "z": 20.0},
        },
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(80, 3, "other_tank"), (120, 2, "test_tank")]},
        vehicle_activation_events=[
            {
                "offset": 90,
                "time_ms": 900,
                "player_slot": 2,
                "vehicle": "test_tank",
            }
        ],
    )

    assert [window["player_slot"] for window in mappings["4"]] == [3, 2]
    assert mappings["4"][0]["start_ms"] == 1000
    assert mappings["4"][1]["start_ms"] == 1300
    assert mappings["4"][1]["mapping_basis"] == "activation-aligned"
    assert track[0]["identity"]["player_slot"] == 3
    assert "mapping_basis" not in track[0]["identity"]
    assert track[1]["identity"]["player_slot"] == 2


def test_ground_track_identity_requires_a_unique_track_for_activation_backfill() -> None:
    tracks = {
        4: [
            {"time_ms": 1000, "stream_offset": 100, "position": {"x": 1.0, "z": 1.0}},
            {"time_ms": 1300, "stream_offset": 130, "position": {"x": 2.0, "z": 2.0}},
        ],
        5: [
            {"time_ms": 1100, "stream_offset": 110, "position": {"x": 3.0, "z": 3.0}},
            {"time_ms": 1400, "stream_offset": 140, "position": {"x": 4.0, "z": 4.0}},
        ],
    }

    mappings = _map_ground_track_identities(
        tracks,
        [],
        {
            2052: [(120, 2, "test_tank")],
            2053: [(130, 2, "test_tank")],
        },
        vehicle_activation_events=[
            {
                "offset": 90,
                "time_ms": 900,
                "player_slot": 2,
                "vehicle": "test_tank",
            }
        ],
    )

    assert mappings["4"][0]["start_ms"] == 1300
    assert mappings["5"][0]["start_ms"] == 1400
    assert all("mapping_basis" not in windows[0] for windows in mappings.values())


def test_ground_track_identity_marks_overlapping_unaligned_uid_ambiguous() -> None:
    tracks = {
        4: [
            {
                "time_ms": time_ms,
                "stream_offset": stream_offset,
                "position": {"x": float(time_ms), "z": 10.0},
            }
            for time_ms, stream_offset in (
                (1000, 100),
                (5000, 500),
                (9000, 900),
                (13000, 1300),
            )
        ],
        5: [
            {
                "time_ms": 12001,
                "stream_offset": 1201,
                "position": {"x": 12.001, "z": 10.0},
            }
        ],
        6: [
            {
                "time_ms": 7000,
                "stream_offset": 710,
                "position": {"x": 8.0, "z": 10.0},
            }
        ],
    }

    mappings = _map_ground_track_identities(
        tracks,
        [],
        {
            2052: [(100, 2, "test_tank")],
            2053: [(1201, 2, "test_tank")],
            2054: [(710, 2, "test_tank")],
        },
        player_names_by_slot={2: "Ranol"},
        vehicle_activation_events=[
            {
                "offset": 90,
                "time_ms": 1000,
                "player_slot": 2,
                "vehicle": "test_tank",
            },
            {
                "offset": 690,
                "time_ms": 7000,
                "player_slot": 2,
                "vehicle": "test_tank",
            },
        ],
    )
    ambiguous = _exclude_overlapping_unaligned_windows(tracks, mappings)

    assert "4" in mappings
    assert "5" not in mappings
    assert mappings["6"][0]["mapping_basis"] == "activation-aligned"
    assert ambiguous == [
        {
            "uid": 5,
            "entity_id": 2053,
            "player_slot": 2,
            "vehicle": "test_tank",
            "start_ms": 12001,
            "end_ms": 12001,
            "ground_samples": 1,
            "reason": "overlaps_activation_aligned_same_vehicle",
        }
    ]
    assert tracks[5][0]["identity"] == {
        "entity_id": 2053,
        "attribution_status": "ambiguous",
        "ambiguity_reason": "overlaps_activation_aligned_same_vehicle",
        "candidate_player_slot": 2,
        "candidate_vehicle": "test_tank",
    }


def test_ground_track_identity_marks_unactivated_same_uid_vehicle_change_ambiguous() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 10.0},
        }
        for time_ms, stream_offset in (
            (1000, 100),
            (1100, 110),
            (1200, 120),
            (1300, 130),
        )
    ]
    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "first_tank"), (120, 2, "second_tank")]},
        player_names_by_slot={2: "Ranol"},
    )

    ambiguous = _exclude_overlapping_unaligned_windows({4: track}, mappings)

    assert "4" not in mappings
    assert ambiguous == [
        {
            "uid": 4,
            "entity_id": 2052,
            "player_slot": 2,
            "vehicle": "first_tank",
            "start_ms": 1000,
            "end_ms": 1100,
            "ground_samples": 2,
            "reason": "same_uid_vehicle_change_without_activation",
            "next_vehicle": "second_tank",
        },
        {
            "uid": 4,
            "entity_id": 2052,
            "player_slot": 2,
            "vehicle": "second_tank",
            "start_ms": 1200,
            "end_ms": 1300,
            "ground_samples": 2,
            "reason": "same_uid_vehicle_change_without_activation",
            "previous_vehicle": "first_tank",
        }
    ]
    assert track[0]["identity"] == {
        "entity_id": 2052,
        "attribution_status": "ambiguous",
        "ambiguity_reason": "same_uid_vehicle_change_without_activation",
        "candidate_player_slot": 2,
        "candidate_vehicle": "first_tank",
    }
    assert track[2]["identity"] == {
        "entity_id": 2052,
        "attribution_status": "ambiguous",
        "ambiguity_reason": "same_uid_vehicle_change_without_activation",
        "candidate_player_slot": 2,
        "candidate_vehicle": "second_tank",
    }


def test_ground_track_identity_keeps_kill_event_attributed_vehicle_transition() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": float(time_ms), "z": 10.0},
        }
        for time_ms, stream_offset in (
            (1000, 100),
            (1100, 110),
            (1200, 120),
            (1300, 130),
        )
    ]
    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(100, 2, "first_tank"), (120, 2, "second_tank")]},
        player_names_by_slot={2: "Ranol"},
        event_attributed_mappings={(2052, 120, 2, "second_tank")},
    )

    ambiguous = _exclude_overlapping_unaligned_windows({4: track}, mappings)

    assert [window["vehicle"] for window in mappings["4"]] == ["second_tank"]
    assert mappings["4"][0]["mapping_basis"] == "kill-event-attributed"
    assert ambiguous == [
        {
            "uid": 4,
            "entity_id": 2052,
            "player_slot": 2,
            "vehicle": "first_tank",
            "start_ms": 1000,
            "end_ms": 1100,
            "ground_samples": 2,
            "reason": "same_uid_vehicle_change_without_activation",
            "next_vehicle": "second_tank",
        }
    ]
    assert track[2]["identity"]["vehicle"] == "second_tank"
    assert track[2]["identity"]["mapping_basis"] == "kill-event-attributed"


def test_initial_lineup_guess_backfills_from_continuous_kill_attributed_track() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": x, "z": 10.0},
        }
        for time_ms, stream_offset, x in (
            (1000, 100, 10.0),
            (1100, 110, 11.0),
            (1200, 120, 12.0),
            (1300, 130, 13.0),
        )
    ]
    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(50, 2, "lineup_first_tank"), (120, 2, "used_tank")]},
        player_names_by_slot={2: "Ranol"},
        event_attributed_mappings={(2052, 120, 2, "used_tank")},
        initial_spawn_mappings={(2052, 50, 2, "lineup_first_tank")},
    )

    ambiguous = _exclude_overlapping_unaligned_windows({4: track}, mappings)

    assert ambiguous == []
    assert len(mappings["4"]) == 1
    assert mappings["4"][0]["vehicle"] == "used_tank"
    assert mappings["4"][0]["mapping_basis"] == "kill-event-backfilled"
    assert (mappings["4"][0]["start_ms"], mappings["4"][0]["end_ms"]) == (
        1000,
        1300,
    )
    assert all(
        sample["identity"]["vehicle"] == "used_tank"
        and sample["identity"]["mapping_basis"] == "kill-event-backfilled"
        for sample in track
    )


def test_initial_lineup_guess_is_not_backfilled_across_a_recorded_death() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": x, "z": 10.0},
        }
        for time_ms, stream_offset, x in (
            (1000, 100, 10.0),
            (1100, 110, 11.0),
            (1200, 120, 12.0),
            (1300, 130, 13.0),
        )
    ]
    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(50, 2, "lineup_first_tank"), (120, 2, "used_tank")]},
        player_names_by_slot={2: "Ranol"},
        owner_death_offsets={(2, "lineup_first_tank"): [115]},
        event_attributed_mappings={(2052, 120, 2, "used_tank")},
        initial_spawn_mappings={(2052, 50, 2, "lineup_first_tank")},
    )

    ambiguous = _exclude_overlapping_unaligned_windows({4: track}, mappings)

    assert [window["vehicle"] for window in mappings["4"]] == ["used_tank"]
    assert mappings["4"][0]["mapping_basis"] == "kill-event-attributed"
    assert ambiguous == [
        {
            "uid": 4,
            "entity_id": 2052,
            "player_slot": 2,
            "vehicle": "lineup_first_tank",
            "start_ms": 1000,
            "end_ms": 1100,
            "ground_samples": 2,
            "reason": "same_uid_vehicle_change_without_activation",
            "next_vehicle": "used_tank",
        }
    ]


def test_initial_lineup_guess_is_not_backfilled_across_a_position_jump() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": stream_offset,
            "position": {"x": x, "z": 10.0},
        }
        for time_ms, stream_offset, x in (
            (1000, 100, 10.0),
            (1100, 110, 11.0),
            (1200, 120, 100.0),
            (1300, 130, 101.0),
        )
    ]
    mappings = _map_ground_track_identities(
        {4: track},
        [],
        {2052: [(50, 2, "lineup_first_tank"), (120, 2, "used_tank")]},
        player_names_by_slot={2: "Ranol"},
        event_attributed_mappings={(2052, 120, 2, "used_tank")},
        initial_spawn_mappings={(2052, 50, 2, "lineup_first_tank")},
    )

    ambiguous = _exclude_overlapping_unaligned_windows({4: track}, mappings)

    assert [window["vehicle"] for window in mappings["4"]] == ["used_tank"]
    assert mappings["4"][0]["mapping_basis"] == "kill-event-attributed"
    assert ambiguous[0]["vehicle"] == "lineup_first_tank"
    assert track[0]["identity"]["attribution_status"] == "ambiguous"


def test_ground_track_identity_rejects_strong_sparse_position_conflicts() -> None:
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": time_ms,
            "position": {"x": 10.0, "z": 20.0},
        }
        for time_ms in (1000, 1100, 1200)
    ]
    candidates = [
        {
            "entity_id": 2052,
            "player_slot": 2,
            "elapsed_seconds": time_ms / 1000,
            "position": {"x": 30.0, "z": 20.0},
            "vehicle": "test_tank",
        }
        for time_ms in (1000, 1100, 1200)
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        candidates,
        {2052: [(1000, 2, "test_tank")]},
    )

    assert mappings == {}
    assert all("identity" not in sample for sample in track)


def test_identity_windows_split_across_long_reuse_gaps() -> None:
    times_and_positions = (
        (1000, 10.0),
        (1100, 11.0),
        (1200, 12.0),
        (5000, 50.0),
        (10000, 100.0),
        (10100, 101.0),
        (10200, 102.0),
    )
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": time_ms,
            "position": {"x": x, "z": 20.0},
        }
        for time_ms, x in times_and_positions
    ]
    candidates = [
        {
            "entity_id": 2052,
            "player_slot": 2,
            "elapsed_seconds": time_ms / 1000,
            "position": {"x": x + 0.1, "z": 20.0},
            "vehicle": "test_tank",
        }
        for time_ms, x in times_and_positions
        if time_ms != 5000
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        candidates,
        {2052: [(1000, 2, "test_tank")]},
    )

    assert [(window["start_ms"], window["end_ms"]) for window in mappings["4"]] == [
        (1000, 5000),
        (10000, 10200),
    ]
    assert track[3]["identity"]["player_slot"] == 2
    assert track[4]["identity"]["entity_id"] == 2052


def test_ground_track_identity_windows_follow_player_and_vehicle_changes() -> None:
    times_and_positions = (
        (1000, 10.0, 2, "Ranol", "first_tank"),
        (1100, 11.0, 2, "Ranol", "first_tank"),
        (1200, 12.0, 2, "Ranol", "first_tank"),
        (2000, 20.0, 3, "OtherPlayer", "second_tank"),
        (2100, 21.0, 3, "OtherPlayer", "second_tank"),
        (2200, 22.0, 3, "OtherPlayer", "second_tank"),
    )
    track = [
        {
            "time_ms": time_ms,
            "stream_offset": time_ms,
            "position": {"x": x, "z": 20.0},
        }
        for time_ms, x, _, _, _ in times_and_positions
    ]
    candidates = [
        {
            "entity_id": 2052,
            "player_slot": player_slot,
            "player_name": player_name,
            "vehicle": vehicle,
            "elapsed_seconds": time_ms / 1000,
            "position": {"x": x + 0.1, "z": 20.0},
        }
        for time_ms, x, player_slot, player_name, vehicle in times_and_positions
    ]

    mappings = _map_ground_track_identities(
        {4: track},
        candidates,
        {
            2052: [
                (1000, 2, "first_tank"),
                (2000, 3, "second_tank"),
            ]
        },
        player_names_by_slot={2: "Ranol", 3: "OtherPlayer"},
    )

    assert [
        (window["player_name"], window["vehicle"])
        for window in mappings["4"]
    ] == [("Ranol", "first_tank"), ("OtherPlayer", "second_tank")]
    assert track[0]["identity"]["player_name"] == "Ranol"
    assert track[3]["identity"]["player_name"] == "OtherPlayer"
    assert all(
        window["mapping_confidence"] == "corroborated"
        for window in mappings["4"]
    )


def test_ground_sync_keeps_point4_and_turret_data_separate() -> None:
    result = _parse_ground_sync(
        _ground_packet(
            point4_floats=(1.0, 2.0, 3.0, 4.0),
            turret_words=(0x10203040, 0x50607080),
        )
    )

    sample = result["tracks"][4][0]
    assert sample["point4_floats"] == [1.0, 2.0, 3.0, 4.0]
    assert sample["turret_states"] == [
        {
            "raw_tag": 2,
            "state_words": [0x10203040, 0x50607080],
            "ammo_word_count": 0,
        }
    ]


def test_new_schema_physics_index_skips_ground_sync_packets() -> None:
    marker = b"\x02\x58\x73\xf0"
    ground_sync_packet = _frame(4, marker + struct.pack("<H", 0x5678))
    other_packet = _frame(2, marker + struct.pack("<H", 0x1234))
    decoder = ReplayStreamDecoderService()

    index = decoder._index_physics_eid_offsets(
        ground_sync_packet + other_packet, _ZSTANDARD_REPLAY_SCHEMA
    )

    assert 0x5678 not in index
    assert len(index[0x1234]) == 1
    assert 0x5678 in decoder._index_physics_eid_offsets(ground_sync_packet)


def test_latest_fixture_respects_death_and_ranol_spawn_zone_origins() -> None:
    replay_path = (
        Path(__file__).parents[1]
        / "replay"
        / "754fb8f000162116"
        / "#2026.12.12 23.34.18.wrpl"
    )
    replay_json_path = (
        replay_path.parent / "replay_2026-12-12_23-09-08_754fb8f000162116.json"
    )
    replay = Replay.model_validate_json(replay_json_path.read_text(encoding="utf-8"))
    player = next(
        player for player in replay.players if player.username == "Crazyman7777"
    )
    death = next(
        death
        for death in player.deaths.vehicles
        if death.victim_vehicle == "sw_pvkv_m43_1963"
    )
    assert replay.start_time is not None
    assert death.time_utc is not None
    death_ms = round((death.time_utc - replay.start_time).total_seconds() * 1000)

    result = extract_movement_data(
        replay_path,
        players=replay.players,
        replay_start_time=replay.start_time,
    )
    m43_windows = [
        (uid, window)
        for uid, windows in result["ground_sync"]["identity_windows"].items()
        for window in windows
        if window.get("player_slot") == player.slot
        and window.get("vehicle") == death.victim_vehicle
    ]

    assert len(m43_windows) == 1
    uid, window = m43_windows[0]
    assert window["end_ms"] < death_ms
    post_death_samples = [
        sample
        for sample in result["ground_sync"]["tracks"][int(uid)]
        if sample["time_ms"] > death_ms
        and sample.get("identity", {}).get("attribution_status") == "post_death"
    ]
    assert post_death_samples
    assert all(sample.get("position") for sample in post_death_samples)

    ranol = next(player for player in replay.players if player.username == "Ranol")
    assert ranol.team == 2
    ranol_windows = [
        (uid, window)
        for uid, windows in result["ground_sync"]["identity_windows"].items()
        for window in windows
        if window.get("player_slot") == ranol.slot
    ]
    assert len(ranol_windows) == 7
    team_zones = (
        (1695.51, 3120.81, 10.0),
        (1678.83, 3128.8, 10.0),
        (1693.92, 3071.03, 10.0),
        (1661.13, 3131.74, 10.0),
        (1661.05, 3096.69, 10.0),
        (1694.98, 3104.22, 10.0),
    )
    for uid_text, window in ranol_windows:
        samples = [
            sample
            for sample in result["ground_sync"]["tracks"][int(uid_text)]
            if window["start_ms"] <= sample["time_ms"] <= window["end_ms"]
            and sample.get("identity", {}).get("player_slot") == ranol.slot
            and sample.get("identity", {}).get("entity_id") == window["entity_id"]
        ]
        assert samples
        first_position = samples[0]["position"]
        assert any(
            math.hypot(first_position["x"] - zone_x, first_position["z"] - zone_z)
            <= radius
            for zone_x, zone_z, radius in team_zones
        ), f"{window['vehicle']} starts outside Team {ranol.team}'s datamined zones"
