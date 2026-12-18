import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from src.common.configuration import MapServiceConfig
from src.common.services.versioned_data_file_index import VersionedDataFileIndex

logger = logging.getLogger(__name__)

MapBounds = tuple[float, float, float, float]
# Bounds are ordered as X-min, X-max, Z-min, Z-max.
SpawnZone = tuple[float, float, float]
SpawnZones = dict[int, dict[int, tuple[SpawnZone, ...]]]
ObjectiveTransform = tuple[tuple[float, float, float], ...]


@dataclass(frozen=True)
class MissionObjective:
    label: str
    target: str
    side: str | None
    shape: str
    transform: ObjectiveTransform


@dataclass(frozen=True)
class MapMetadata:
    map_bounds: MapBounds | None = None
    mission_battle_areas: tuple[MapBounds, ...] = ()
    spawn_zones: SpawnZones = field(default_factory=dict)
    mission_objectives: tuple[MissionObjective, ...] = ()


class MapService:
    """Loads versioned map bounds, mission areas, objectives, and spawn zones."""

    def __init__(self, config: MapServiceConfig | None = None):
        self._config = config or MapServiceConfig()
        self._data_index = VersionedDataFileIndex(
            self._config.processed_map_data_directory_path,
            self._config.game_version_to_release_datetime_file_path,
            "processed_map_data",
        )
        self._data_by_path: dict[PurePosixPath, dict] = {}

    def get_map_metadata(
        self,
        map_name: str,
        mission_settings_path: str | None = None,
        *,
        search_datetime: datetime | None = None,
    ) -> MapMetadata:
        normalized_map_name = map_name.casefold()
        if not re.fullmatch(r"[a-z0-9_]+", normalized_map_name):
            raise ValueError(f"Invalid datamine map name: {map_name!r}")

        mission_path = self._mission_datamine_path(mission_settings_path)
        search_datetime = search_datetime or datetime.now()
        data_path = self._data_index.get_file_path(search_datetime)
        if data_path is None:
            logger.warning(
                "No processed map data is available for search datetime %s",
                search_datetime,
            )
            return MapMetadata()

        data = self._load_map_data_bucket(data_path)
        maps = data.get("maps")
        missions = data.get("missions")
        if not isinstance(maps, dict) or not isinstance(missions, dict):
            raise ValueError(f"Invalid processed map data structure in {data_path}")

        map_data = maps.get(normalized_map_name)
        map_bounds = self._validated_bounds(
            map_data.get("map_bounds") if isinstance(map_data, dict) else None,
            data_path,
        )
        spawn_zones = self._validated_spawn_zones(
            map_data.get("spawn_zones") if isinstance(map_data, dict) else None,
            data_path,
        )
        if map_bounds is None:
            logger.warning(
                "Map %s was not found in processed data %s",
                normalized_map_name,
                data_path,
            )

        mission_battle_areas: tuple[MapBounds, ...] = ()
        mission_objectives: tuple[MissionObjective, ...] = ()
        if mission_path is not None:
            mission_key = mission_path.relative_to(
                PurePosixPath("mis.vromfs.bin_u")
            ).with_suffix(".blk")
            mission_data = missions.get(mission_key.as_posix())
            raw_areas = (
                mission_data.get("mission_battle_areas")
                if isinstance(mission_data, dict)
                else None
            )
            if raw_areas is None:
                logger.warning(
                    "Mission %s was not found in processed data %s",
                    mission_key,
                    data_path,
                )
            elif not isinstance(raw_areas, list):
                raise ValueError(
                    f"Invalid mission battle areas for {mission_key} in {data_path}"
                )
            else:
                validated_areas = [
                    self._validated_bounds(area, data_path) for area in raw_areas
                ]
                if any(area is None for area in validated_areas):
                    raise ValueError(
                        f"Invalid mission battle areas for {mission_key} in {data_path}"
                    )
                mission_battle_areas = tuple(validated_areas)
            mission_objectives = self._validated_mission_objectives(
                mission_data.get("mission_objectives")
                if isinstance(mission_data, dict)
                else None,
                data_path,
            )

        return MapMetadata(
            map_bounds=map_bounds,
            mission_battle_areas=mission_battle_areas,
            spawn_zones=spawn_zones,
            mission_objectives=mission_objectives,
        )

    def _load_map_data_bucket(self, data_path: Path) -> dict:
        path = Path(data_path)
        cached_data = self._data_by_path.get(PurePosixPath(path.as_posix()))
        if cached_data is not None:
            return cached_data

        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise ValueError(f"Expected a JSON object in {path}")
        self._data_by_path[PurePosixPath(path.as_posix())] = data
        return data

    @staticmethod
    def _validated_bounds(value: object, source_path: object) -> MapBounds | None:
        if value is None:
            return None
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 4
            or not all(
                isinstance(coordinate, (int, float))
                and math.isfinite(coordinate)
                for coordinate in value
            )
        ):
            raise ValueError(f"Invalid map bounds in {source_path}: {value!r}")
        return (
            float(value[0]),
            float(value[1]),
            float(value[2]),
            float(value[3]),
        )

    @staticmethod
    def _mission_datamine_path(
        mission_settings_path: str | None,
    ) -> PurePosixPath | None:
        if not mission_settings_path:
            return None

        mission_path = PurePosixPath(mission_settings_path.replace("\\", "/"))
        if (
            mission_path.is_absolute()
            or ".." in mission_path.parts
            or len(mission_path.parts) < 3
            or mission_path.parts[:2] != ("gamedata", "missions")
            or mission_path.suffix.casefold() not in {".blk", ".blkx"}
            or any(
                not re.fullmatch(r"[a-zA-Z0-9_.-]+", part)
                for part in mission_path.parts
            )
        ):
            raise ValueError(
                f"Invalid datamine mission settings path: {mission_settings_path!r}"
            )

        mission_path = mission_path.with_suffix(".blkx")
        return PurePosixPath("mis.vromfs.bin_u") / mission_path

    @staticmethod
    def _map_bounds(
        document: dict | None, datamine_path: PurePosixPath
    ) -> MapBounds | None:
        if document is None:
            return None

        corner_0 = document.get("tankMapCoord0")
        corner_1 = document.get("tankMapCoord1")
        if not (
            isinstance(corner_0, list)
            and len(corner_0) >= 2
            and isinstance(corner_1, list)
            and len(corner_1) >= 2
        ):
            logger.warning(
                "Datamined map bounds are missing in %s", datamine_path
            )
            return None

        x_values = (corner_0[0], corner_1[0])
        z_values = (corner_0[1], corner_1[1])
        if not all(
            isinstance(value, (int, float)) and math.isfinite(value)
            for value in (*x_values, *z_values)
        ):
            raise ValueError(f"Invalid map coordinate bounds in {datamine_path}")

        return (
            float(min(x_values)),
            float(max(x_values)),
            float(min(z_values)),
            float(max(z_values)),
        )

    @staticmethod
    def _mission_map_name(document: dict) -> str | None:
        mission_settings = document.get("mission_settings")
        mission = (
            mission_settings.get("mission")
            if isinstance(mission_settings, dict)
            else None
        )
        level = mission.get("level") if isinstance(mission, dict) else None
        if not isinstance(level, str):
            return None

        level_path = PurePosixPath(level.replace("\\", "/"))
        if (
            len(level_path.parts) != 2
            or level_path.parts[0].casefold() != "levels"
            or level_path.suffix.casefold() != ".bin"
        ):
            return None

        map_name = level_path.stem.casefold()
        if not re.fullmatch(r"[a-z0-9_]+", map_name):
            raise ValueError(f"Invalid Datamine mission map name: {level!r}")
        return map_name

    @staticmethod
    def _spawn_zones(
        document: dict | None, datamine_path: object
    ) -> dict[int, dict[int, dict[int, SpawnZone]]]:
        if document is None:
            return {}

        areas = document.get("areas")
        if not isinstance(areas, dict):
            return {}

        spawn_zones: dict[int, dict[int, dict[int, SpawnZone]]] = {}
        for area_name, area in areas.items():
            match = re.fullmatch(
                r"t(?P<team>[1-9]\d*)_tankSpawn(?P<spawn>\d+)_zone(?P<zone>\d+)",
                area_name,
                re.IGNORECASE,
            )
            if match is None:
                continue
            if not isinstance(area, dict) or area.get("type") != "Sphere":
                raise ValueError(
                    f"Invalid ground spawn zone {area_name!r} in {datamine_path}"
                )

            transform = area.get("tm")
            if (
                not isinstance(transform, list)
                or len(transform) != 4
                or any(not isinstance(axis, list) or len(axis) != 3 for axis in transform)
                or not all(
                    isinstance(value, (int, float)) and math.isfinite(value)
                    for axis in transform
                    for value in axis
                )
            ):
                raise ValueError(
                    f"Invalid ground spawn transform for {area_name!r} in {datamine_path}"
                )

            center = transform[3]
            radius = max(
                math.hypot(*axis) for axis in transform[:3]
            )
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError(
                    f"Invalid ground spawn radius for {area_name!r} in {datamine_path}"
                )

            team = int(match.group("team"))
            spawn_index = int(match.group("spawn"))
            zone_index = int(match.group("zone"))
            spawn_zones.setdefault(team, {}).setdefault(spawn_index, {})[
                zone_index
            ] = (float(center[0]), float(center[2]), float(radius))

        return spawn_zones

    @staticmethod
    def _validated_spawn_zones(
        value: object, source_path: object
    ) -> SpawnZones:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError(f"Invalid spawn zones in {source_path}: {value!r}")

        validated: SpawnZones = {}
        for team_key, groups in value.items():
            if not isinstance(team_key, str) or not re.fullmatch(r"[1-9]\d*", team_key):
                raise ValueError(f"Invalid spawn team in {source_path}: {team_key!r}")
            if not isinstance(groups, dict):
                raise ValueError(f"Invalid spawn groups in {source_path}: {groups!r}")

            team = int(team_key)
            validated_groups: dict[int, tuple[SpawnZone, ...]] = {}
            for spawn_key, zones in groups.items():
                if (
                    not isinstance(spawn_key, str)
                    or not re.fullmatch(r"[1-9]\d*", spawn_key)
                    or not isinstance(zones, list)
                ):
                    raise ValueError(
                        f"Invalid spawn group in {source_path}: {spawn_key!r}"
                    )

                validated_zones: list[SpawnZone] = []
                for zone in zones:
                    if (
                        not isinstance(zone, list)
                        or len(zone) != 3
                        or not all(
                            isinstance(coordinate, (int, float))
                            and math.isfinite(coordinate)
                            for coordinate in zone
                        )
                        or zone[2] <= 0
                    ):
                        raise ValueError(
                            f"Invalid spawn zone in {source_path}: {zone!r}"
                        )
                    validated_zones.append(
                        (float(zone[0]), float(zone[1]), float(zone[2]))
                    )
                validated_groups[int(spawn_key)] = tuple(validated_zones)
            validated[team] = validated_groups

        return validated

    @classmethod
    def _mission_battle_areas(
        cls, document: dict | None, datamine_path: PurePosixPath
    ) -> tuple[MapBounds, ...]:
        if document is None:
            return ()

        areas = document.get("areas")
        if not isinstance(areas, dict):
            logger.warning("Mission area definitions are missing in %s", datamine_path)
            return ()

        targets = cls._find_battle_area_targets(document)
        bounds: list[MapBounds] = []
        for target in targets:
            area = areas.get(target)
            area_bounds = cls._box_bounds(area, datamine_path, target)
            if area_bounds is not None and area_bounds not in bounds:
                bounds.append(area_bounds)

        if not bounds:
            logger.warning(
                "No datamined battle-area boxes were found in %s", datamine_path
            )
        return tuple(bounds)

    @staticmethod
    def _find_battle_area_targets(document: dict) -> list[str]:
        targets: list[str] = []

        def visit(value: object) -> None:
            if isinstance(value, dict):
                battle_area = value.get("battleArea")
                if isinstance(battle_area, dict):
                    target = battle_area.get("target")
                    if isinstance(target, str) and target not in targets:
                        targets.append(target)
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(document)
        return targets

    @classmethod
    def _mission_objectives(
        cls, document: dict | None, datamine_path: object
    ) -> list[dict[str, object]]:
        if document is None:
            return []

        objective_icons = cls._find_mission_objective_icons(document)
        if not objective_icons:
            return []

        areas = document.get("areas")
        if not isinstance(areas, dict):
            logger.warning(
                "Mission objective area definitions are missing in %s",
                datamine_path,
            )
            return []

        objectives: list[dict[str, object]] = []
        seen: set[tuple[str, str, str | None]] = set()
        for icon in objective_icons:
            icon_type = icon["icontype"]
            target = icon.get("target")
            if not isinstance(target, str):
                logger.warning(
                    "Mission objective icon %s has no valid target in %s",
                    icon_type,
                    datamine_path,
                )
                continue
            area = areas.get(target)
            if not isinstance(area, dict):
                logger.warning(
                    "Mission objective target %s was not found in %s",
                    target,
                    datamine_path,
                )
                continue

            shape = area.get("type")
            transform = area.get("tm")
            if not isinstance(shape, str) or not shape:
                raise ValueError(
                    f"Invalid mission objective shape for {target!r} in {datamine_path}"
                )
            if (
                not isinstance(transform, list)
                or len(transform) != 4
                or any(
                    not isinstance(axis, list) or len(axis) != 3
                    for axis in transform
                )
                or not all(
                    isinstance(value, (int, float)) and math.isfinite(value)
                    for axis in transform
                    for value in axis
                )
            ):
                raise ValueError(
                    f"Invalid mission objective transform for {target!r} in {datamine_path}"
                )

            side = icon.get("side")
            if side is not None and not isinstance(side, str):
                raise ValueError(
                    f"Invalid mission objective side for {target!r} in {datamine_path}"
                )
            label = icon_type[len("basezone_") :]
            if not label:
                logger.warning(
                    "Mission objective icon has no label in %s",
                    datamine_path,
                )
                continue
            objective_key = (label.casefold(), target.casefold(), side)
            if objective_key in seen:
                continue
            seen.add(objective_key)
            objectives.append(
                {
                    "label": label,
                    "target": target,
                    "side": side,
                    "shape": shape,
                    "transform": [
                        [float(value) for value in axis] for axis in transform
                    ],
                }
            )
        return objectives

    @staticmethod
    def _find_mission_objective_icons(document: dict) -> list[dict]:
        icons: list[dict] = []

        def visit(value: object) -> None:
            if isinstance(value, dict):
                raw_icons = value.get("icon")
                if isinstance(raw_icons, dict):
                    raw_icons = [raw_icons]
                if isinstance(raw_icons, list):
                    for icon in raw_icons:
                        if (
                            isinstance(icon, dict)
                            and isinstance(icon.get("icontype"), str)
                            and icon["icontype"].casefold().startswith("basezone_")
                        ):
                            icons.append(icon)
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(document)
        return icons

    @staticmethod
    def _validated_mission_objectives(
        value: object, source_path: object
    ) -> tuple[MissionObjective, ...]:
        if value is None:
            return ()
        if not isinstance(value, list):
            raise ValueError(
                f"Invalid mission objectives in {source_path}: {value!r}"
            )

        objectives: list[MissionObjective] = []
        for objective in value:
            if not isinstance(objective, dict):
                raise ValueError(
                    f"Invalid mission objective in {source_path}: {objective!r}"
                )
            label = objective.get("label")
            target = objective.get("target")
            side = objective.get("side")
            shape = objective.get("shape")
            transform = objective.get("transform")
            if (
                not isinstance(label, str)
                or not label
                or not isinstance(target, str)
                or not target
                or (side is not None and not isinstance(side, str))
                or not isinstance(shape, str)
                or not shape
                or not isinstance(transform, list)
                or len(transform) != 4
                or any(
                    not isinstance(axis, list) or len(axis) != 3
                    for axis in transform
                )
                or not all(
                    isinstance(value, (int, float)) and math.isfinite(value)
                    for axis in transform
                    for value in axis
                )
            ):
                raise ValueError(
                    f"Invalid mission objective in {source_path}: {objective!r}"
                )
            objectives.append(
                MissionObjective(
                    label=label,
                    target=target,
                    side=side,
                    shape=shape,
                    transform=tuple(
                        tuple(float(value) for value in axis)
                        for axis in transform
                    ),
                )
            )
        return tuple(objectives)

    @staticmethod
    def _box_bounds(
        area: object, datamine_path: PurePosixPath, target: str
    ) -> MapBounds | None:
        if not isinstance(area, dict) or area.get("type") != "Box":
            logger.warning(
                "Skipping unsupported battle-area shape %s in %s",
                target,
                datamine_path,
            )
            return None

        transform = area.get("tm")
        if (
            not isinstance(transform, list)
            or len(transform) != 4
            or any(not isinstance(axis, list) or len(axis) != 3 for axis in transform)
        ):
            raise ValueError(
                f"Invalid battle-area transform for {target!r} in {datamine_path}"
            )

        if not all(
            isinstance(value, (int, float)) and math.isfinite(value)
            for axis in transform
            for value in axis
        ):
            raise ValueError(
                f"Non-finite battle-area transform for {target!r} in {datamine_path}"
            )

        center = transform[3]
        # The transformed half-axes project to the AABB extents on map X and Z.
        x_radius = sum(abs(axis[0]) for axis in transform[:3])
        z_radius = sum(abs(axis[2]) for axis in transform[:3])
        return (
            float(center[0] - x_radius),
            float(center[0] + x_radius),
            float(center[2] - z_radius),
            float(center[2] + z_radius),
        )
