import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


class VersionedDataFileIndex:
    """Indexes versioned JSON data files by their game-version release datetime."""

    def __init__(
        self,
        data_directory_path: Path,
        release_datetime_file_path: Path,
        filename_prefix: str,
    ):
        self._data_directory_path = data_directory_path
        self._release_datetime_file_path = release_datetime_file_path
        self._filename_prefix = f"{filename_prefix}."
        self._paths_by_datetime = self._index_data_files()
        self._datetimes = sorted(self._paths_by_datetime, reverse=True)

    @property
    def paths_by_datetime(self) -> dict[datetime, Path]:
        return self._paths_by_datetime

    @property
    def datetimes(self) -> list[datetime]:
        return self._datetimes

    def get_file_path(self, search_datetime: datetime) -> Path | None:
        if not self._datetimes:
            return None

        if search_datetime.tzinfo is not None:
            search_datetime = search_datetime.astimezone(timezone.utc).replace(tzinfo=None)

        best_datetime = next(
            (bucket for bucket in self._datetimes if search_datetime >= bucket),
            self._datetimes[0],
        )
        return self._paths_by_datetime[best_datetime]

    def _index_data_files(self) -> dict[datetime, Path]:
        if not self._data_directory_path.exists():
            raise ValueError(f"Data directory not found at {self._data_directory_path}")
        if not self._release_datetime_file_path.exists():
            raise ValueError(
                f"Game version to release datetime file not found at {self._release_datetime_file_path}"
            )

        with open(self._release_datetime_file_path, "r", encoding="utf-8") as file:
            version_to_datetime = json.load(file)
        if not isinstance(version_to_datetime, dict):
            raise ValueError(
                f"Expected a JSON object in {self._release_datetime_file_path}"
            )

        datetime_to_path: dict[datetime, Path] = {}
        for data_path in self._data_directory_path.glob(f"{self._filename_prefix}*.json"):
            version = data_path.stem[len(self._filename_prefix) :]
            release_datetime_string = version_to_datetime.get(version)
            if not isinstance(release_datetime_string, str):
                logger.warning(
                    "Game version %s from file %s has no release datetime; skipping",
                    version,
                    data_path,
                )
                continue

            try:
                release_datetime = datetime.fromisoformat(release_datetime_string)
            except ValueError as error:
                logger.error(
                    "Invalid release datetime for game version %s in %s: %s",
                    version,
                    self._release_datetime_file_path,
                    error,
                )
                continue

            if release_datetime.tzinfo is not None:
                release_datetime = release_datetime.astimezone(timezone.utc).replace(tzinfo=None)
            datetime_to_path[release_datetime] = data_path

        return datetime_to_path
