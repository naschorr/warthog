import logging
from pathlib import Path

from src.common.services.map_service import MapService
from src.common.utilities import JsonTools
from src.data_grabber.configuration import MapDataProcessorConfig

logger = logging.getLogger(__name__)


class MapDataProcessor:
    """Processes map bounds, mission areas and objectives, and ground spawn zones."""

    def __init__(self, config: MapDataProcessorConfig):
        self._config = config

    def get_datamined_file_paths(self) -> list[Path]:
        return [
            self._config.map_files_directory_path,
            self._config.mission_files_directory_path,
        ]

    def is_version_processed(self, repository_version: str) -> bool:
        return self._output_path(repository_version).is_file()

    def process_data(self, *, repository_version: str, repository_path: Path) -> None:
        if not repository_path.is_dir():
            raise ValueError(
                f"Repository path {repository_path} does not exist or is not a directory."
            )

        maps: dict[str, dict[str, object]] = {}
        map_directory = repository_path / self._config.map_files_directory_path
        if not map_directory.is_dir():
            raise FileNotFoundError(f"Datamined map directory was not found: {map_directory}")
        for map_path in sorted(map_directory.glob("*.blkx")):
            document = JsonTools.load_json(map_path)
            if not isinstance(document, dict):
                raise ValueError(f"Expected a JSON object in {map_path}")
            bounds = MapService._map_bounds(document, map_path)
            if bounds is not None:
                maps[map_path.stem.casefold()] = {"map_bounds": list(bounds)}

        missions: dict[str, dict[str, object]] = {}
        mission_directory = repository_path / self._config.mission_files_directory_path
        if not mission_directory.is_dir():
            raise FileNotFoundError(
                f"Datamined mission directory was not found: {mission_directory}"
            )

        map_names_by_directory: dict[Path, set[str]] = {}
        for mission_path in sorted(mission_directory.glob("*/*.blkx")):
            document = JsonTools.load_json(mission_path)
            if not isinstance(document, dict):
                raise ValueError(f"Expected a JSON object in {mission_path}")
            map_name = MapService._mission_map_name(document)
            if map_name is not None:
                map_names_by_directory.setdefault(mission_path.parent, set()).add(
                    map_name
                )

        spawn_zone_records: dict[
            str, list[tuple[int, int, int, tuple[float, float, float]]]
        ] = {}
        for mission_path in sorted(mission_directory.rglob("*.blkx")):
            document = JsonTools.load_json(mission_path)
            if not isinstance(document, dict):
                raise ValueError(f"Expected a JSON object in {mission_path}")
            mission_battle_areas = ()
            if MapService._find_battle_area_targets(document):
                mission_battle_areas = MapService._mission_battle_areas(
                    document, mission_path
                )
            mission_objectives = MapService._mission_objectives(
                document, mission_path
            )
            if mission_battle_areas or mission_objectives:
                mission_key = mission_path.relative_to(
                    repository_path / "mis.vromfs.bin_u"
                ).with_suffix(".blk")
                mission_data = missions.setdefault(mission_key.as_posix(), {})
                if mission_battle_areas:
                    mission_data["mission_battle_areas"] = [
                        list(area) for area in mission_battle_areas
                    ]
                if mission_objectives:
                    mission_data["mission_objectives"] = mission_objectives

            map_folder = mission_directory / mission_path.relative_to(
                mission_directory
            ).parts[0]
            map_names = map_names_by_directory.get(map_folder, set())
            for map_name in map_names:
                for team, spawn_groups in MapService._spawn_zones(
                    document, mission_path
                ).items():
                    records = spawn_zone_records.setdefault(map_name, [])
                    for spawn_index, zones in spawn_groups.items():
                        records.extend(
                            (team, spawn_index, zone_index, zone)
                            for zone_index, zone in zones.items()
                        )

        spawn_zone_count = 0
        for map_name, records in spawn_zone_records.items():
            map_data = maps.setdefault(map_name, {})
            serialized_zones: dict[str, dict[str, list[list[float]]]] = {}
            unique_records = sorted(set(records))
            spawn_zone_count += len(unique_records)
            for team, spawn_index, _, zone in unique_records:
                serialized_zones.setdefault(str(team), {}).setdefault(
                    str(spawn_index), []
                ).append(list(zone))
            map_data["spawn_zones"] = serialized_zones

        output_data = {"maps": maps, "missions": missions}
        output_path = self._output_path(repository_version)
        JsonTools.save_json(output_data, output_path)
        objective_count = sum(
            len(mission.get("mission_objectives", []))
            for mission in missions.values()
        )
        logger.info(
            "Saved map metadata for %s: %d maps, %d missions, %d mission objectives, and %d spawn zones to %s",
            repository_version,
            len(maps),
            len(missions),
            objective_count,
            spawn_zone_count,
            output_path,
        )

    def _output_path(self, repository_version: str) -> Path:
        return (
            self._config.processed_data_directory_path
            / f"processed_map_data.{repository_version}.json"
        )
