import logging

logger = logging.getLogger(__name__)

import struct
from datetime import datetime, timedelta
from typing import Any, Callable, Optional
from pathlib import Path

from src.common.enums import BattleVehicleClassType, BattleType, PlatformType, Country
from src.common.services.vehicle_service import VehicleService
from src.replay_data_grabber.models import Replay, Player
from src.replay_data_grabber.models.deaths import Deaths
from src.replay_data_grabber.models.death_detail import DeathDetail
from src.replay_data_grabber.models.kill_detail import KillDetail
from src.replay_data_grabber.services.replay_movement_service import (
    populate_player_movement,
)
from src.replay_data_grabber.services.replay_stream_decoder_service import (
    ReplayStreamDecoderService,
)
from src.replay_data_grabber.services.wt_ext_cli_client_service import (
    WtExtCliClientService,
)


class ReplayParserService:
    """
    Service for parsing War Thunder replay files (.wrpl).

    This service can extract metadata and player data from War Thunder replay files.
    For full results parsing, it requires the wt_ext_cli tool.
    """

    MAGIC = b"\xe5\xac\x00\x10"
    HEADER_SIZE = 912
    HEADER_OFFSET = 740

    def __init__(
        self,
        *,
        vehicle_service: VehicleService,
        wt_ext_cli_client_service: WtExtCliClientService,
    ):
        """
        Initialize the replay parser service.
        """
        self._vehicle_service = vehicle_service
        self._wt_ext_cli_client_service = wt_ext_cli_client_service
        self._replay_stream_decoder = ReplayStreamDecoderService(vehicle_service)

    ## Methods

    def load_replay(
        self, file_path: Path, bytes_to_read: Optional[int] = None
    ) -> bytes:
        """Load replay bytes from disk and validate the replay header."""
        if not file_path.exists():
            raise FileNotFoundError(f"Replay file not found: {file_path}")

        with open(file_path, "rb") as f:
            data = f.read() if bytes_to_read is None else f.read(bytes_to_read)

        required_size = self.HEADER_SIZE if bytes_to_read is None else bytes_to_read
        if len(data) < required_size:
            raise ValueError(
                f"Replay file is too small to contain the requested replay data: {file_path}"
            )

        if data[:4] != self.MAGIC:
            raise ValueError(
                "Invalid magic number, not a valid War Thunder replay file"
            )

        return data

    def _parse_replay_header(self, replay_data: bytes) -> dict[str, Any]:
        """Parse the replay header from raw replay bytes."""
        if len(replay_data) < self.HEADER_OFFSET:
            raise ValueError("Replay data is too small to contain a valid header")

        if replay_data[:4] != self.MAGIC:
            raise ValueError(
                "Invalid magic number, not a valid War Thunder replay file"
            )

        offset = 4
        version = struct.unpack_from("<I", replay_data, offset)[0]
        offset += 4

        level = self._read_string(replay_data, offset, 128)
        offset += 128

        level_settings = self._read_string(replay_data, offset, 260)
        offset += 260

        _ = self._read_string(replay_data, offset, 128)
        offset += 128

        environment = self._read_string(replay_data, offset, 128)
        offset += 128

        visibility = self._read_string(replay_data, offset, 32)
        offset += 32

        results_offset = struct.unpack_from("<I", replay_data, offset)[0]
        offset += 4

        battle_type = BattleType.UNKNOWN
        if len(replay_data) >= offset + 1:
            difficulty_byte = replay_data[offset]
            difficulty_value = int(difficulty_byte & 0x0F)
            if difficulty_value == 0:
                battle_type = BattleType.ARCADE
            elif difficulty_value == 5:
                battle_type = BattleType.REALISTIC
            elif difficulty_value == 10:
                battle_type = BattleType.SIMULATION
        offset += 1

        offset += 35

        session_type = replay_data[offset] if len(replay_data) > offset else 0
        offset += 1

        offset += 7

        session_id = format(struct.unpack_from("<Q", replay_data, offset)[0], "x")
        offset += 8

        offset += 4
        offset += 4
        offset += 32

        loc_name = self._read_string(replay_data, offset, 128)
        offset += 128

        start_time = None
        if len(replay_data) >= offset + 4:
            start_time = datetime.fromtimestamp(
                struct.unpack_from("<I", replay_data, offset)[0]
            )
        offset += 4

        time_limit_minutes = (
            struct.unpack_from("<I", replay_data, offset)[0]
            if len(replay_data) >= offset + 4
            else 0
        )
        offset += 4

        score_limit = (
            struct.unpack_from("<I", replay_data, offset)[0]
            if len(replay_data) >= offset + 4
            else 0
        )
        offset += 4

        # Skip the unmodeled header block before the battle-class string.
        offset += 48
        battle_class_raw = self._read_string(replay_data, offset, 128)
        battle_class = (
            BattleVehicleClassType.AIR_GROUND
            if "air_ground" in battle_class_raw.casefold()
            else BattleVehicleClassType.AIR
        )
        offset += 128

        battle_kill_streak = self._read_string(replay_data, offset, 128)
        offset += 128

        return {
            "version": version,
            "level": level,
            "level_settings": level_settings,
            "battle_type": battle_type,
            "environment": environment,
            "visibility": visibility,
            "results_offset": results_offset,
            "session_type": session_type,
            "session_id": session_id,
            "loc_name": loc_name,
            "start_time": start_time,
            "time_limit_minutes": time_limit_minutes,
            "score_limit": score_limit,
            "battle_class": battle_class,
            "battle_kill_streak": battle_kill_streak,
        }

    def parse_replay_data(self, replay_data: bytes) -> Replay:
        """
        Parse War Thunder replay data from bytes.

        Args:
            data: Raw bytes from a .wrpl file

        Returns:
            Replay object containing parsed replay information

        Raises:
            ValueError: If the data is not a valid replay file
        """
        ## TODO: The replay object should be constructed after the parts have been processed, and it should have stricter typing
        replay = Replay()

        header = self._parse_replay_header(replay_data)

        replay.version = header["version"]
        logger.debug(f"Replay version: {replay.version}")

        replay.level = header["level"].replace("levels/", "").replace(".bin", "")
        replay.level_settings = header["level_settings"]
        replay.environment = header["environment"]
        replay.visibility = header["visibility"]
        replay.battle_type = header["battle_type"]
        replay.session_type = header["session_type"]
        replay.session_id = header["session_id"]
        replay.loc_name = header["loc_name"]
        replay.start_time = header["start_time"]
        replay.time_limit_minutes = header["time_limit_minutes"]
        replay.score_limit = header["score_limit"]
        replay.battle_class = header["battle_class"]
        replay.battle_kill_streak = header["battle_kill_streak"]

        results_offset = header["results_offset"]

        logger.info(
            f"Parsed replay header: {replay.session_id} - {replay.level} ({replay.battle_type})"
        )

        # Parse results if we have wt_ext_cli
        results = {}
        if results_offset > 0:
            try:
                results = self._wt_ext_cli_client_service.unpack_raw_blk(
                    replay_data[results_offset:]
                )
            except Exception as e:
                logger.error(f"Error unpacking results: {e}")
        else:
            logger.debug("No results data available in replay file")
        self._parse_results(replay, results)

        # Decode rec_data stream for per-vehicle kills/deaths and awards.
        # Players retain their original result-array slots even when metadata is missing.
        # Pass authoritative BLK kill/death counts and team assignments so the
        # decoder can reject excess kill events, cap EID attribution, enforce
        # cross-team constraints, and fill gaps via timeline inference.
        players_by_slot = {
            player.slot if player.slot is not None else index: player
            for index, player in enumerate(replay.players)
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
            veh_caps: dict[str, int] = {}
            for d in getattr(player.deaths, "vehicles", []) or []:
                veh = getattr(d, "victim_vehicle", None)
                if not veh:
                    continue
                veh_caps[veh] = veh_caps.get(veh, 0) + 1
            if veh_caps:
                slot_vehicle_death_caps[slot] = veh_caps
        slot_teams = {
            slot: player.team
            for slot, player in players_by_slot.items()
            if player.team is not None
        }
        # First vehicle in each player's BLK lineup = their initial-spawn vehicle.
        # Passed to the stream decoder so M6 can recover initial EIDs when the
        # physics-predate guard would otherwise discard the attribution.
        slot_initial_vehicles = {
            slot: player.lineup[0]
            for slot, player in players_by_slot.items()
            if player.lineup
        }
        try:
            stream_result = self._replay_stream_decoder.decode_from_raw_replay(
                replay_data,
                slot_deaths=slot_deaths,
                slot_vehicle_death_caps=slot_vehicle_death_caps,
                slot_air_kill_caps=slot_air_kill_caps,
                slot_kill_caps=slot_kill_caps,
                slot_teams=slot_teams,
                slot_initial_vehicles=slot_initial_vehicles,
            )
            self._apply_stream_result(replay, stream_result)
        except Exception as exc:
            logger.warning(f"Stream decode failed, skipping vehicle-level stats: {exc}")

        # Build the author player object. Some replays omit a matching author entry
        # in the results/playerInfo data, so we must not raise if the author is missing.
        author_user_id_raw = results.get("authorUserId", "")
        author_user_id = (
            str(author_user_id_raw) if author_user_id_raw is not None else ""
        )
        replay.author = next(
            (player for player in replay.players if player.user_id == author_user_id),
            replay.author,
        )
        if author_user_id and replay.author.user_id != author_user_id:
            logger.warning(f"No author player found for authorUserId: {author_user_id}")

        return replay

    def parse_replay_file(self, file_path: Path) -> Replay:
        """
        Parse a War Thunder replay file.

        Args:
            file_path: Path to the .wrpl replay file

        Returns:
            Replay object containing parsed replay information

        Raises:
            FileNotFoundError: If the replay file doesn't exist
            ValueError: If the file is not a valid replay file
        """
        if not file_path.exists():
            raise FileNotFoundError(f"Replay file not found: {file_path}")

        logger.info(f"Parsing replay file: {file_path}")

        try:
            data = self.load_replay(file_path)
            replay = self.parse_replay_data(data)

            replay.end_time = self._get_replay_end_time_from_filename(file_path)
            populate_player_movement(file_path, replay)
            return replay
        except Exception as e:
            logger.error(f"Error parsing replay file {file_path}: {e}")
            raise

    @staticmethod
    def _get_replay_end_time_from_filename(file_path: Path) -> datetime:
        replay_timestamp = file_path.stem
        if replay_timestamp.startswith("#"):
            replay_timestamp = replay_timestamp[1:]

        timestamp_length = len("YYYY.MM.DD HH.MM.SS")
        timestamp = replay_timestamp[:timestamp_length]
        if len(replay_timestamp) < timestamp_length or (
            len(replay_timestamp) > timestamp_length
            and not replay_timestamp[timestamp_length].isspace()
        ):
            raise ValueError(
                f"Replay filename does not start with a timestamp: {file_path.name}"
            )
        return datetime.strptime(timestamp, "%Y.%m.%d %H.%M.%S")

    def get_session_id_from_replay_file(self, file_path: Path) -> str:
        """Extract the session ID from a raw .wrpl file without full replay parsing."""
        data = self.load_replay(file_path, self.HEADER_OFFSET)
        header = self._parse_replay_header(data)
        return header["session_id"]

    def get_start_time_from_replay_file(self, file_path: Path) -> datetime:
        """Extract the replay start time from a raw .wrpl file without full parsing."""
        data = self.load_replay(file_path, self.HEADER_SIZE)
        header = self._parse_replay_header(data)
        if header["start_time"] is None:
            raise ValueError("Replay header does not contain a valid start time")
        return header["start_time"]

    def _read_string(self, data: bytes, offset: int, length: int) -> str:
        """Read a null-terminated string from the data."""
        string_data = data[offset : offset + length]
        null_index = string_data.find(b"\x00")
        if null_index != -1:
            string_data = string_data[:null_index]
        return string_data.decode("utf-8", errors="ignore")

    def _parse_results(self, replay: Replay, results: dict[str, Any]) -> None:
        """
        Parse the results JSON data and populate the replay object.

        Args:
            replay: Replay object to populate (in place)
            results: Parsed JSON results from wt_ext_cli
        """
        replay.status = results.get("status", "left")
        replay.time_played = results.get("timePlayed", 0.0)
        players_array = results.get("player", [])
        ui_scripts_data = results.get("uiScriptsData", {})
        players_info = ui_scripts_data.get("playersInfo", {})

        for slot, player_data in enumerate(players_array):
            user_id = str(player_data.get("userId", ""))

            # Find matching player info
            player_info = None
            for info_key, info_value in players_info.items():
                if str(info_value.get("id", "")) == user_id:
                    player_info = info_value
                    break

            if player_info:
                player = self._create_player_from_json(
                    player_info,
                    player_data,
                    replay.battle_class,
                    replay.battle_type,
                    replay.start_time,
                )
            else:
                username = player_data.get("name")
                if user_id in ("", "-1") or not username:
                    logger.debug(
                        f"Skipping empty player result at slot {slot} without player info"
                    )
                    continue
                logger.warning(
                    f"No player info found for user ID: {user_id}; "
                    "using results player data"
                )
                player = self._create_player_from_results_data(player_data)

            player.slot = slot
            replay.players.append(player)

        # Set the replay battle rating to the highest player battle rating
        for player in replay.players:
            if player.battle_rating and player.battle_rating > replay.battle_rating:
                replay.battle_rating = player.battle_rating

    def _apply_stream_result(self, replay: Replay, stream_result) -> None:
        """
        Merge StreamDecodeResult data into the already-built Player objects.

        The stream decoder keys data by 0-indexed slot derived from entity names:
          t1_playerNN_0 -> slot NN-1  (slots  0-15)
          t2_playerNN_0 -> slot NN-1+16  (slots 16-31)

        Despite the t1/t2 prefix, these groups do NOT correspond to the JSON
        `team` field (1 or 2). The slot is the player's 0-indexed position in
        the results player array (players_array from wt_ext_cli). Player.slot
        preserves that position when records without player metadata are omitted.
        """
        from src.replay_data_grabber.services.replay_stream_decoder_service import (
            StreamDecodeResult,
        )

        if not isinstance(stream_result, StreamDecodeResult):
            return

        # Build slot -> Player map from original result-array positions.
        slot_map: dict[int, "Player"] = {}
        for i, player in enumerate(replay.players):
            slot = player.slot if player.slot is not None else i
            player.slot = slot
            slot_map[slot] = player

        # Apply vehicle_kills
        for slot, veh_counts in stream_result.vehicle_kills.items():
            player = slot_map.get(slot)
            if player is None:
                logger.debug(f"Stream: no player at slot {slot} for vehicle_kills")
                continue
            for veh, count in veh_counts.items():
                if player.lineup and veh not in player.lineup:
                    logger.debug(
                        f"Stream: skipping vehicle kill for {veh} not in BLK lineup for slot {slot}"
                    )
                    continue
                player.vehicle_kills[veh] = player.vehicle_kills.get(veh, 0) + count

        # Apply vehicle_deaths (best-effort)
        for slot, veh_counts in stream_result.vehicle_deaths.items():
            player = slot_map.get(slot)
            if player is None:
                logger.debug(f"Stream: no player at slot {slot} for vehicle_deaths")
                continue
            for veh, count in veh_counts.items():
                if player.lineup and veh not in player.lineup:
                    logger.debug(
                        f"Stream: skipping vehicle death for {veh} not in BLK lineup for slot {slot}"
                    )
                    continue
                player.vehicle_deaths[veh] = player.vehicle_deaths.get(veh, 0) + count

        # Apply awards
        for slot, award_list in stream_result.awards.items():
            player = slot_map.get(slot)
            if player is None:
                logger.debug(f"Stream: no player at slot {slot} for awards")
                continue
            player.awards.extend(award_list)

        # Preserve the authoritative BLK lineup.
        # Stream timeline data is used only for death attribution and should not
        # mutate the replay's official player lineup.

        # Apply per-event kill/death detail records
        _TICK_DURATION_S = 0.1  # ~10 Hz simulation tick rate
        for detail in stream_result.kill_details:
            killer_player = slot_map.get(detail.killer_slot)
            victim_player = (
                slot_map.get(detail.victim_slot)
                if detail.victim_slot is not None
                else None
            )
            victim_user_id = (
                victim_player.user_id if victim_player is not None else None
            )
            killer_user_id = (
                killer_player.user_id if killer_player is not None else None
            )

            # Use embedded game time when available (accurate to ~0.5 s);
            # fall back to the fixed 0.1 s/tick estimate otherwise.
            if (
                replay.start_time is not None
                and stream_result.tick_game_times
                and detail.tick_idx < len(stream_result.tick_game_times)
                and stream_result.tick_game_times[detail.tick_idx] > 0
            ):
                time_utc = replay.start_time + timedelta(
                    milliseconds=stream_result.tick_game_times[detail.tick_idx]
                )
            elif replay.start_time is not None:
                time_utc = replay.start_time + timedelta(
                    seconds=detail.tick_idx * _TICK_DURATION_S
                )
            else:
                time_utc = None

            # Append KillDetail for every kill event where the killer is known;
            # victim fields may be None when the victim left no EID trace in the stream.
            if killer_player is not None:
                killer_player.kills.vehicles.append(
                    KillDetail(
                        killer_vehicle=detail.killer_vehicle,
                        killer_user_id=killer_player.user_id,
                        killer_username=killer_player.username,
                        killer_slot=detail.killer_slot,
                        victim_vehicle=detail.victim_vehicle,
                        victim_user_id=victim_user_id,
                        victim_username=(
                            victim_player.username
                            if victim_player is not None
                            else None
                        ),
                        victim_slot=detail.victim_slot,
                        time_utc=time_utc,
                    )
                )

            # Only append DeathDetail when victim vehicle + killer user_id are both resolved
            if (
                victim_player is not None
                and detail.victim_vehicle is not None
                and killer_user_id is not None
                and detail.victim_death_counted
            ):
                victim_player.deaths.vehicles.append(
                    DeathDetail(
                        victim_vehicle=detail.victim_vehicle,
                        victim_user_id=victim_player.user_id,
                        victim_username=victim_player.username,
                        victim_slot=detail.victim_slot,
                        killer_vehicle=detail.killer_vehicle,
                        killer_user_id=killer_user_id,
                        killer_username=(
                            killer_player.username
                            if killer_player is not None
                            else None
                        ),
                        killer_slot=detail.killer_slot,
                        time_utc=time_utc,
                    )
                )

        logger.info(
            f"Stream stats applied: "
            f"{sum(len(v) for v in stream_result.vehicle_kills.values())} vehicle-kill entries, "
            f"{sum(len(v) for v in stream_result.vehicle_deaths.values())} vehicle-death entries, "
            f"{sum(len(v) for v in stream_result.awards.values())} award entries "
            f"across {len(slot_map)} players"
        )

    def _get_player_battle_rating(
        self,
        battle_class: BattleVehicleClassType,
        battle_type: BattleType,
        lineup: list[str],
        *,
        battle_datetime: Optional[datetime] = None,
    ) -> float:
        """
        Get the battle rating for a player's vehicle lineup.
        """
        battle_rating = self._get_transformed_player_battle_rating(
            max, battle_class, battle_type, lineup, battle_datetime=battle_datetime
        )
        if battle_rating is not None:
            return battle_rating

        raise ValueError(
            f"Unable to determine battle rating for lineup: {lineup} and battle_type: {battle_type}"
        )

    def _get_player_min_battle_rating(
        self,
        battle_class: BattleVehicleClassType,
        battle_type: BattleType,
        lineup: list[str],
        *,
        battle_datetime: Optional[datetime] = None,
    ) -> float:
        """
        Get the minimum battle rating for a player's vehicle lineup.
        """
        battle_rating = self._get_transformed_player_battle_rating(
            min, battle_class, battle_type, lineup, battle_datetime=battle_datetime
        )
        if battle_rating is not None:
            return battle_rating

        raise ValueError(
            f"Unable to determine minimum battle rating for lineup: {lineup} and battle_type: {battle_type}"
        )

    def _get_player_mean_battle_rating(
        self,
        battle_class: BattleVehicleClassType,
        battle_type: BattleType,
        lineup: list[str],
        *,
        battle_datetime: Optional[datetime] = None,
    ) -> float:
        """
        Get the mean battle rating for a player's vehicle lineup.
        """

        def compute_battle_rating_mean(battle_ratings: list[float]) -> float:
            return round(sum(battle_ratings) / len(battle_ratings), 2)

        battle_rating = self._get_transformed_player_battle_rating(
            compute_battle_rating_mean,
            battle_class,
            battle_type,
            lineup,
            battle_datetime=battle_datetime,
        )
        if battle_rating is not None:
            return battle_rating

        raise ValueError(
            f"Unable to determine mean battle rating for lineup: {lineup} and battle_type: {battle_type}"
        )

    def _get_transformed_player_battle_rating(
        self,
        transform_func: Callable,
        battle_class: BattleVehicleClassType,
        battle_type: BattleType,
        lineup: list[str],
        *,
        battle_datetime: Optional[datetime] = None,
    ) -> float:
        """
        Get the battle rating for a player's vehicle lineup.
        """
        vehicles = []
        for vehicle_name in lineup:
            vehicle = self._vehicle_service.get_vehicles_by_internal_name(
                vehicle_name, search_datetime=battle_datetime
            )
            if vehicle:
                vehicles.append(vehicle)

        battle_ratings = []
        for vehicle in vehicles:
            ## Load the vehicle's battle rating container depending on this replay's battle_class
            battle_rating_container = vehicle.battle_rating[battle_class]

            ## Load the correct battle rating based on the replay's battle_type
            if battle_type == BattleType.ARCADE:
                battle_ratings.append(battle_rating_container.arcade)
            elif battle_type == BattleType.REALISTIC:
                battle_ratings.append(battle_rating_container.realistic)
            elif battle_type == BattleType.SIMULATION:
                battle_ratings.append(battle_rating_container.simulation)
            else:
                raise ValueError(f"Unknown battle type: {battle_type}")

        if not battle_ratings:
            logger.warning(
                "No battle ratings found for lineup %r (battle class=%s, battle type=%s); using 0.0",
                lineup,
                battle_class,
                battle_type,
            )
            return 0.0

        battle_rating = transform_func(battle_ratings)
        return battle_rating

    @staticmethod
    def _apply_player_results_data(player: Player, player_data: dict[str, Any]) -> None:
        player.kills.air = player_data.get("kills", 0)
        player.kills.ground = player_data.get("groundKills", 0)
        player.kills.naval = player_data.get("navalKills", 0)
        player.kills.team = player_data.get("teamKills", 0)
        player.kills.ai_air = player_data.get("aiKills", 0)
        player.kills.ai_ground = player_data.get("aiGroundKills", 0)
        player.kills.ai_naval = player_data.get("aiNavalKills", 0)

        player.assists = player_data.get("assists", 0)
        player.deaths = Deaths(total=player_data.get("deaths", 0))
        player.capture_zone = player_data.get("captureZone", 0)
        player.damage_zone = player_data.get("damageZone", 0)
        player.score = player_data.get("score", 0)
        player.award_damage = player_data.get("awardDamage", 0)
        player.missile_evades = player_data.get("missileEvades", 0)

    def _create_player_from_results_data(self, player_data: dict[str, Any]) -> Player:
        player = Player()
        player.user_id = str(player_data.get("userId", ""))
        player.username = str(player_data.get("name", ""))
        player.squadron_tag = player_data.get("clanTag") or None
        player.team = player_data.get("team")
        player.squad = player_data.get("squadId")
        player.auto_squad = bool(player_data.get("autoSquad", 1))
        self._apply_player_results_data(player, player_data)
        return player

    def _create_player_from_json(
        self,
        player_info: dict[str, Any],
        player_data: dict[str, Any],
        battle_class: BattleVehicleClassType,
        battle_type: BattleType,
        start_time: Optional[datetime] = None,
    ) -> Player:
        """Create a Player object from JSON data."""
        player = Player()

        # Player identity fields
        player.user_id = str(player_info.get("id", ""))
        player.squadron_id = str(player_info.get("clanId", ""))
        player.squadron_tag = player_info.get("clanTag", "")

        # Clean up username and platform
        username = player_info.get("name", "")
        platform = player_info.get("platform", "")
        player.platform = platform
        if "xbox" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.XBOXLIVE
        elif "ps" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.PSN
        elif "win" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.PC
        elif "mac" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.PC
        elif "linux" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.PC
        elif "pc" in platform.lower():
            player.username = username.split("@")[0]
            player.platform_type = PlatformType.PC
        else:
            raise ValueError(f"Unknown platform type: {platform}")

        # Clean up squadron data
        if player.squadron_id == "-1":
            player.squadron_id = None
        if not player.squadron_tag:
            player.squadron_tag = None

        # Set the country
        player.country = Country.get_country_by_name(player_info.get("country", ""))

        # Vehicle lineup
        crafts = player_info.get("crafts", {})
        player.lineup = list(crafts.values())
        player.is_premium = self._vehicle_service.is_vehicle_premium(
            player.lineup, search_datetime=start_time
        )

        # Replay metadata
        player.team = player_data.get("team")
        player.squad = player_data.get("squadId")
        player.auto_squad = bool(player_data.get("autoSquad", 1))
        player.tier = player_info.get("tier")
        player.rank = player_info.get("rank")
        player.m_rank = player_info.get("mrank")
        player.wait_time = player_info.get("wait_time", 0.0)
        player.battle_rating = self._get_player_battle_rating(
            battle_class, battle_type, player.lineup, battle_datetime=start_time
        )
        player.min_battle_rating = self._get_player_min_battle_rating(
            battle_class, battle_type, player.lineup, battle_datetime=start_time
        )
        player.mean_battle_rating = self._get_player_mean_battle_rating(
            battle_class, battle_type, player.lineup, battle_datetime=start_time
        )

        self._apply_player_results_data(player, player_data)

        return player
