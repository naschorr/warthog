import json
import logging
import shutil
from bisect import bisect_right
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from src.common.clients import GitRepositoryClient
from src.replay_data_grabber.services.replay_manager_service import ReplayManagerService
from src.data_grabber.configuration.configuration_models import (
    DataGrabberOrchestratorConfig,
)

logger = logging.getLogger(__name__)


class DataProcessor(Protocol):
    def get_datamined_file_paths(self) -> list[Path]: ...

    def is_version_processed(self, repository_version: str) -> bool: ...

    def process_data(self, *, repository_version: str, repository_path: Path) -> None: ...


class DataGrabberOrchestrator:
    """Runs all configured datamine processors against matching game-version tags."""

    _CACHE_MANIFEST_NAME = ".warthog_datamine_manifest.json"
    _TAG_RELEASE_DATETIMES_NAME = ".warthog_datamine_tag_release_datetimes.json"

    def __init__(
        self,
        config: DataGrabberOrchestratorConfig,
        *,
        data_processors: list[DataProcessor],
        replay_manager_service: ReplayManagerService,
    ):
        self._config = config
        self._data_processors = data_processors
        self._replay_manager_service = replay_manager_service
        self._working_directory = config.working_directory_path
        self._repository_url = str(config.repository_url)
        self._game_versions = config.game_versions
        self._datamine_data_dir = config.datamine_data_directory_path
        self._store_datamine_data = config.store_datamine_data
        self._skip_stored_datamine_data = config.skip_stored_datamine_data
        self._release_datetimes_path = config.game_version_release_datetimes_file_path
        self._tag_release_datetimes: dict[str, datetime] = {}
        self._git_repository_client = GitRepositoryClient(
            repository_url=self._repository_url,
            repository_dir_path=self._working_directory,
        )

    def get_game_versions(self) -> list[str]:
        if self._game_versions:
            self._tag_release_datetimes = self._load_cached_tag_release_datetimes()
            return self._game_versions

        loaded_replays = self._replay_manager_service.loaded_replays
        replay_start_times = [
            replay.start_time
            for replay in loaded_replays.values()
            if replay.start_time is not None
        ]
        raw_replay_files = self._replay_manager_service.discover_raw_replay_files(
            self._replay_manager_service._raw_replay_dir_path
        )
        if not replay_start_times and not raw_replay_files:
            raise ValueError(
                "Unable to determine game versions because no raw or processed replay files were available. "
                "Please add .wrpl files to the replay directory and retry."
            )

        for replay_file, session_id in raw_replay_files.items():
            if session_id in loaded_replays:
                continue
            try:
                replay_start_times.append(
                    self._replay_manager_service._replay_parser_service.get_start_time_from_replay_file(
                        replay_file
                    )
                )
            except Exception as error:
                logger.debug(
                    "Skipping raw replay file %s while determining replay dates: %s",
                    replay_file,
                    error,
                )

        if not replay_start_times:
            raise ValueError(
                "Unable to determine game versions because no replay start times were available. "
                "Please check that replay files contain valid start times and retry."
            )

        replay_start_times = [
            self._normalize_datetime(replay_start_time)
            for replay_start_time in replay_start_times
        ]
        self._tag_release_datetimes = self._load_cached_tag_release_datetimes()
        if (
            self._tag_release_datetimes
            and max(replay_start_times) <= max(self._tag_release_datetimes.values())
        ):
            tags_with_release_datetimes = sorted(
                (release_datetime, version)
                for version, release_datetime in self._tag_release_datetimes.items()
            )
            logger.info(
                "Using %d cached Datamine tag release dates",
                len(tags_with_release_datetimes),
            )
        else:
            if not self._git_repository_client.is_cloned:
                self._git_repository_client.clone_partial(
                    sparse_paths=self._all_datamined_file_paths()
                )

            tags_with_release_datetimes = []
            for tag_ref in self._git_repository_client.get_tags():
                try:
                    release_datetime = self._normalize_datetime(
                        tag_ref.commit.committed_datetime
                    )
                    tags_with_release_datetimes.append(
                        (release_datetime, tag_ref.name)
                    )
                except Exception as error:
                    logger.debug(
                        "Could not get commit date for tag %s: %s",
                        tag_ref.name,
                        error,
                    )

            tags_with_release_datetimes.sort(key=lambda item: (item[0], item[1]))
            if tags_with_release_datetimes:
                self._tag_release_datetimes = {
                    version: release_datetime
                    for release_datetime, version in tags_with_release_datetimes
                }
                self._save_cached_tag_release_datetimes(
                    self._tag_release_datetimes
                )

        if not tags_with_release_datetimes:
            logger.warning("No game-version tags were available to cover the loaded replays")
            return []

        tag_release_datetimes = [
            release_datetime for release_datetime, _ in tags_with_release_datetimes
        ]
        selected_versions = set()
        for replay_start_time in replay_start_times:
            tag_index = bisect_right(tag_release_datetimes, replay_start_time) - 1
            if tag_index < 0:
                logger.warning(
                    "No game-version tag was released at or before replay time %s",
                    replay_start_time,
                )
                continue
            selected_versions.add(tags_with_release_datetimes[tag_index][1])

        selected_tags = [
            version
            for _, version in tags_with_release_datetimes
            if version in selected_versions
        ]
        logger.info(
            "Selected %d of %d game-version tags to cover %d replay dates",
            len(selected_tags),
            len(tags_with_release_datetimes),
            len(replay_start_times),
        )
        return selected_tags

    def run_orchestrator(self) -> None:
        release_datetime_map = self._load_game_version_release_datetimes()
        self._clean_working_directory()

        try:
            for version in self.get_game_versions():
                pending_processors = [
                    processor
                    for processor in self._data_processors
                    if not processor.is_version_processed(version)
                ]
                if not pending_processors and version in release_datetime_map:
                    logger.info("Skipping fully processed game version %s", version)
                    continue

                required_paths = self._unique_file_paths(
                    pending_processors
                )
                local_datamine_path = self._get_local_datamine_path(
                    version, required_paths
                )
                release_datetime = release_datetime_map.get(
                    version, self._tag_release_datetimes.get(version)
                )
                needs_repository = local_datamine_path is None or release_datetime is None
                if needs_repository:
                    if not self._git_repository_client.is_cloned:
                        self._git_repository_client.clone_partial(
                            sparse_paths=self._all_datamined_file_paths()
                        )

                    try:
                        self._git_repository_client.checkout_branch(version)
                    except Exception as error:
                        logger.error("Error checking out version %s: %s", version, error)
                        continue

                if local_datamine_path is None:
                    repository_path = Path(
                        self._git_repository_client.repository.working_dir
                    )
                else:
                    repository_path = local_datamine_path

                if release_datetime is None:
                    release_datetime = self._git_repository_client.get_head_date(
                        utc=True
                    )

                for processor in pending_processors:
                    processor.process_data(
                        repository_version=version,
                        repository_path=repository_path,
                    )

                release_datetime_map[version] = release_datetime
                self._save_game_version_release_datetimes(release_datetime_map)

                if (
                    pending_processors
                    and self._store_datamine_data
                    and local_datamine_path is None
                ):
                    self._store_datamined_files(
                        repository_path, version, required_paths
                    )
        finally:
            self._clean_working_directory()

    def _all_datamined_file_paths(self) -> list[Path]:
        return self._unique_file_paths(self._data_processors)

    @staticmethod
    def _unique_file_paths(processors: list[DataProcessor]) -> list[Path]:
        return sorted(
            {
                file_path
                for processor in processors
                for file_path in processor.get_datamined_file_paths()
            },
            key=lambda path: path.as_posix(),
        )

    def _get_local_datamine_path(
        self, version: str, required_paths: list[Path]
    ) -> Path | None:
        if not required_paths:
            return None

        candidate_path = self._datamine_data_dir / version
        if not candidate_path.is_dir():
            return None
        if self._skip_stored_datamine_data:
            logger.info(
                "Ignoring stored datamine data for %s because skip_stored_datamine_data is enabled",
                version,
            )
            return None
        if self._has_complete_local_datamine_data(candidate_path, required_paths):
            logger.info("Using stored datamine data for %s from %s", version, candidate_path)
            return candidate_path

        logger.warning(
            "Stored datamine data for %s is incomplete; cloning fresh data.", version
        )
        return None

    @staticmethod
    def _has_complete_local_datamine_data(
        local_path: Path, required_paths: list[Path]
    ) -> bool:
        manifest_path = local_path / DataGrabberOrchestrator._CACHE_MANIFEST_NAME
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except json.JSONDecodeError as error:
            logger.warning("Ignoring invalid datamine cache manifest %s: %s", manifest_path, error)
            return False

        if not isinstance(manifest, dict):
            return False
        stored_paths = manifest.get("paths")
        stored_files = manifest.get("files")
        if (
            not isinstance(stored_paths, list)
            or not isinstance(stored_files, list)
            or not all(isinstance(path, str) for path in stored_paths)
            or not all(isinstance(path, str) for path in stored_files)
        ):
            return False

        if not {path.as_posix() for path in required_paths}.issubset(stored_paths):
            return False
        if not all((local_path / file_path).is_file() for file_path in stored_files):
            return False
        return all(
            (local_path / file_path).is_dir()
            for file_path in required_paths
            if not file_path.suffix
        )

    def _store_datamined_files(
        self, repository_path: Path, version: str, required_paths: list[Path]
    ) -> None:
        version_directory = self._datamine_data_dir / version
        copied_files: set[str] = set()
        for file_path in required_paths:
            source_path = repository_path / file_path
            destination_path = version_directory / file_path
            if source_path.is_dir():
                shutil.copytree(source_path, destination_path, dirs_exist_ok=True)
                copied_files.update(
                    child.relative_to(repository_path).as_posix()
                    for child in source_path.rglob("*")
                    if child.is_file()
                )
            elif source_path.is_file():
                destination_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_path, destination_path)
                copied_files.add(file_path.as_posix())
            else:
                raise FileNotFoundError(
                    f"Expected datamined input was not found: {source_path}"
                )
        manifest = {
            "paths": [file_path.as_posix() for file_path in required_paths],
            "files": sorted(copied_files),
        }
        (version_directory / self._CACHE_MANIFEST_NAME).write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
        )

    def _load_game_version_release_datetimes(self) -> dict[str, datetime]:
        with open(self._release_datetimes_path, "r", encoding="utf-8") as file:
            raw_map = json.load(file)
        if not isinstance(raw_map, dict):
            raise ValueError(f"Expected a JSON object in {self._release_datetimes_path}")

        release_datetime_map = {}
        for version, datetime_string in raw_map.items():
            if not isinstance(version, str) or not isinstance(datetime_string, str):
                raise ValueError(f"Invalid release datetime entry for game version {version!r}")
            try:
                release_datetime_map[version] = datetime.fromisoformat(datetime_string)
            except ValueError as error:
                raise ValueError(
                    f"Invalid release datetime for game version {version}: {datetime_string!r}"
                ) from error
        return release_datetime_map

    def _save_game_version_release_datetimes(
        self, release_datetime_map: dict[str, datetime]
    ) -> None:
        with open(self._release_datetimes_path, "w", encoding="utf-8") as file:
            json.dump(release_datetime_map, file, indent=4, default=str)

    def _load_cached_tag_release_datetimes(self) -> dict[str, datetime]:
        index_path = self._datamine_data_dir / self._TAG_RELEASE_DATETIMES_NAME
        try:
            raw_index = json.loads(index_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError as error:
            logger.warning(
                "Ignoring invalid Datamine tag date index %s: %s",
                index_path,
                error,
            )
            return {}

        if (
            not isinstance(raw_index, dict)
            or raw_index.get("repository_url") != self._repository_url
            or not isinstance(raw_index.get("tags"), dict)
        ):
            logger.warning("Ignoring invalid Datamine tag date index %s", index_path)
            return {}

        tag_release_datetimes: dict[str, datetime] = {}
        for version, datetime_string in raw_index["tags"].items():
            if not isinstance(version, str) or not isinstance(datetime_string, str):
                logger.warning(
                    "Ignoring invalid Datamine tag date entry in %s",
                    index_path,
                )
                return {}
            try:
                tag_release_datetimes[version] = self._normalize_datetime(
                    datetime.fromisoformat(datetime_string)
                )
            except ValueError:
                logger.warning(
                    "Ignoring invalid Datamine tag release date for %s in %s",
                    version,
                    index_path,
                )
                return {}
        return tag_release_datetimes

    def _save_cached_tag_release_datetimes(
        self, tag_release_datetimes: dict[str, datetime]
    ) -> None:
        self._datamine_data_dir.mkdir(parents=True, exist_ok=True)
        index_path = self._datamine_data_dir / self._TAG_RELEASE_DATETIMES_NAME
        raw_index = {
            "repository_url": self._repository_url,
            "tags": {
                version: release_datetime.isoformat()
                for version, release_datetime in tag_release_datetimes.items()
            },
        }
        index_path.write_text(json.dumps(raw_index, indent=2), encoding="utf-8")

    @staticmethod
    def _normalize_datetime(value: datetime) -> datetime:
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def _clean_working_directory(self) -> None:
        if self._working_directory.exists():
            logger.info("Cleaning working directory %s", self._working_directory)
            try:
                shutil.rmtree(self._working_directory)
            except PermissionError:
                import subprocess

                try:
                    subprocess.run(
                        ["rmdir", "/S", "/Q", str(self._working_directory)],
                        shell=True,
                        check=True,
                        capture_output=True,
                    )
                except subprocess.CalledProcessError as error:
                    logger.error("Failed to clean working directory: %s", error)
                    try:
                        subprocess.run(
                            ["attrib", "-R", str(self._working_directory / "*"), "/S"],
                            shell=True,
                            capture_output=True,
                        )
                        shutil.rmtree(self._working_directory)
                    except Exception as cleanup_error:
                        logger.error(
                            "Final working-directory cleanup attempt failed: %s",
                            cleanup_error,
                        )
        self._working_directory.mkdir(parents=True, exist_ok=True)
