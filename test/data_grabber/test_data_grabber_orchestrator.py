import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.common
from src.data_grabber.configuration import DataGrabberOrchestratorConfig
from src.data_grabber.services.data_grabber_orchestrator import DataGrabberOrchestrator


class FakeVehicleDataProcessor:
    def __init__(self, release_datetimes_path: Path, *, fail_version: str | None = None):
        self._release_datetimes_path = release_datetimes_path
        self._fail_version = fail_version
        self.processed_versions: list[str] = []
        self.processed_repository_paths: list[Path] = []
        self.completed_versions: set[str] = set()

    def get_datamined_file_paths(self) -> list[Path]:
        return []

    def is_version_processed(self, repository_version: str) -> bool:
        return repository_version in self.completed_versions

    def process_data(self, *, repository_version: str, repository_path: Path):
        self.processed_versions.append(repository_version)
        self.processed_repository_paths.append(repository_path)
        if repository_version == self._fail_version:
            raise RuntimeError(f"Failed to process {repository_version}")
        self.completed_versions.add(repository_version)


class FakeGitRepositoryClient:
    def __init__(self, repository_path: Path, tags=()):
        self.repository = SimpleNamespace(working_dir=repository_path)
        self.is_cloned = False
        self.checked_out_versions: list[str] = []
        self.cloned_sparse_paths: list[Path] = []
        self._tags = tags

    def clone_partial(self, *, sparse_paths: list[Path]) -> None:
        self.is_cloned = True
        self.cloned_sparse_paths = sparse_paths

    def get_tags(self):
        return self._tags

    def checkout_branch(self, version: str) -> None:
        self.checked_out_versions.append(version)

    def get_head_date(self, *, utc: bool = False) -> datetime:
        return datetime(2025, 2, 3, 4, 5, 6)


def create_orchestrator(
    tmp_path: Path,
    *,
    versions: list[str] | None,
    processor: FakeVehicleDataProcessor,
    release_datetimes_path: Path,
    replay_manager_service=None,
    tags=(),
) -> DataGrabberOrchestrator:
    config = DataGrabberOrchestratorConfig(
        working_directory_path=tmp_path / "working",
        game_versions=versions or [],
        datamine_data_directory_path=tmp_path / "datamine",
        store_datamine_data=False,
        game_version_release_datetimes_file_path=release_datetimes_path,
    )
    orchestrator = DataGrabberOrchestrator(
        config,
        data_processors=[processor],
        replay_manager_service=replay_manager_service,
    )
    orchestrator._git_repository_client = FakeGitRepositoryClient(tmp_path / "repository", tags)
    orchestrator._clean_working_directory = lambda: None
    return orchestrator


def test_selects_tags_covering_processed_and_raw_replay_dates(tmp_path: Path):
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text("{}", encoding="utf-8")
    replay_dates = [datetime(2025, 1, 15)]
    processed_raw_replay = tmp_path / "processed.wrpl"
    raw_replay_dates = {
        processed_raw_replay: datetime(2025, 2, 1),
        tmp_path / "raw-one.wrpl": datetime(2025, 4, 10),
        tmp_path / "raw-two.wrpl": datetime(2025, 4, 12),
    }
    raw_replay_session_ids = {
        processed_raw_replay: "0",
        tmp_path / "raw-one.wrpl": "raw-one",
        tmp_path / "raw-two.wrpl": "raw-two",
    }
    parsed_raw_replays = []

    def get_replay_start_time(path: Path) -> datetime:
        parsed_raw_replays.append(path)
        return raw_replay_dates[path]

    replay_manager_service = SimpleNamespace(
        loaded_replays={
            str(index): SimpleNamespace(start_time=replay_date)
            for index, replay_date in enumerate(replay_dates)
        },
        _raw_replay_dir_path=tmp_path,
        discover_raw_replay_files=lambda _: raw_replay_session_ids,
        _replay_parser_service=SimpleNamespace(
            get_start_time_from_replay_file=get_replay_start_time
        ),
    )
    tags = [
        SimpleNamespace(
            name="future-version",
            commit=SimpleNamespace(committed_datetime=datetime(2025, 5, 1, tzinfo=timezone.utc)),
        ),
        SimpleNamespace(
            name="spring-version",
            commit=SimpleNamespace(committed_datetime=datetime(2025, 3, 1, tzinfo=timezone.utc)),
        ),
        SimpleNamespace(
            name="winter-version",
            commit=SimpleNamespace(committed_datetime=datetime(2025, 1, 1, tzinfo=timezone.utc)),
        ),
    ]
    orchestrator = create_orchestrator(
        tmp_path,
        versions=None,
        processor=FakeVehicleDataProcessor(release_datetimes_path),
        release_datetimes_path=release_datetimes_path,
        replay_manager_service=replay_manager_service,
        tags=tags,
    )

    assert orchestrator.get_game_versions() == ["winter-version", "spring-version"]
    assert parsed_raw_replays == [tmp_path / "raw-one.wrpl", tmp_path / "raw-two.wrpl"]
    tag_index_path = (
        tmp_path
        / "datamine"
        / DataGrabberOrchestrator._TAG_RELEASE_DATETIMES_NAME
    )
    assert json.loads(tag_index_path.read_text(encoding="utf-8"))["tags"] == {
        "future-version": "2025-05-01T00:00:00",
        "spring-version": "2025-03-01T00:00:00",
        "winter-version": "2025-01-01T00:00:00",
    }

    cached_orchestrator = create_orchestrator(
        tmp_path,
        versions=None,
        processor=FakeVehicleDataProcessor(release_datetimes_path),
        release_datetimes_path=release_datetimes_path,
        replay_manager_service=replay_manager_service,
        tags=(),
    )
    assert cached_orchestrator.get_game_versions() == [
        "winter-version",
        "spring-version",
    ]
    assert cached_orchestrator._git_repository_client.cloned_sparse_paths == []


def test_skips_versions_in_release_datetime_map_and_preserves_existing_entries(tmp_path: Path):
    release_datetimes_path = tmp_path / "release_datetimes.json"
    existing_datetime = "2025-01-01 00:00:00"
    release_datetimes_path.write_text(
        json.dumps({"already-processed": existing_datetime}),
        encoding="utf-8",
    )
    processor = FakeVehicleDataProcessor(release_datetimes_path)
    processor.completed_versions.add("already-processed")
    orchestrator = create_orchestrator(
        tmp_path,
        versions=["already-processed", "new-version"],
        processor=processor,
        release_datetimes_path=release_datetimes_path,
    )

    orchestrator.run_orchestrator()

    assert processor.processed_versions == ["new-version"]
    assert orchestrator._git_repository_client.checked_out_versions == ["new-version"]
    assert json.loads(release_datetimes_path.read_text(encoding="utf-8")) == {
        "already-processed": existing_datetime,
        "new-version": "2025-02-03 04:05:06",
    }


def test_failed_version_is_not_written_but_successful_versions_are_preserved(tmp_path: Path):
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text("{}", encoding="utf-8")
    processor = FakeVehicleDataProcessor(release_datetimes_path, fail_version="failed-version")
    orchestrator = create_orchestrator(
        tmp_path,
        versions=["successful-version", "failed-version"],
        processor=processor,
        release_datetimes_path=release_datetimes_path,
    )

    with pytest.raises(RuntimeError, match="Failed to process failed-version"):
        orchestrator.run_orchestrator()

    assert processor.processed_versions == ["successful-version", "failed-version"]
    assert json.loads(release_datetimes_path.read_text(encoding="utf-8")) == {
        "successful-version": "2025-02-03 04:05:06"
    }


def test_processes_missing_flavor_even_when_release_datetime_is_known(tmp_path: Path):
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text(
        json.dumps({"known-version": "2025-01-01 00:00:00"}),
        encoding="utf-8",
    )
    vehicle_processor = FakeVehicleDataProcessor(release_datetimes_path)
    vehicle_processor.completed_versions.add("known-version")
    vehicle_processor.get_datamined_file_paths = lambda: [
        Path("char.vromfs.bin_u") / "config" / "wpcost.blkx"
    ]
    map_processor = FakeVehicleDataProcessor(release_datetimes_path)
    map_processor.get_datamined_file_paths = lambda: [
        Path("aces.vromfs.bin_u") / "levels"
    ]
    config = DataGrabberOrchestratorConfig(
        working_directory_path=tmp_path / "working",
        game_versions=["known-version"],
        datamine_data_directory_path=tmp_path / "datamine",
        store_datamine_data=False,
        game_version_release_datetimes_file_path=release_datetimes_path,
    )
    orchestrator = DataGrabberOrchestrator(
        config,
        data_processors=[vehicle_processor, map_processor],
        replay_manager_service=None,
    )
    fake_git_client = FakeGitRepositoryClient(tmp_path / "repository")
    orchestrator._git_repository_client = fake_git_client
    orchestrator._clean_working_directory = lambda: None

    orchestrator.run_orchestrator()

    assert vehicle_processor.processed_versions == []
    assert map_processor.processed_versions == ["known-version"]
    assert fake_git_client.cloned_sparse_paths == [
        Path("aces.vromfs.bin_u") / "levels",
        Path("char.vromfs.bin_u") / "config" / "wpcost.blkx",
    ]


def test_processes_from_complete_cache_without_checkout_and_skips_existing_data(
    tmp_path: Path,
):
    version = "known-version"
    release_datetimes_path = tmp_path / "release_datetimes.json"
    release_datetimes_path.write_text("{}", encoding="utf-8")
    existing_processor = FakeVehicleDataProcessor(release_datetimes_path)
    existing_processor.completed_versions.add(version)
    cached_processor = FakeVehicleDataProcessor(release_datetimes_path)
    cached_path = Path("aces.vromfs.bin_u") / "levels"
    cached_processor.get_datamined_file_paths = lambda: [cached_path]

    cache_version_path = tmp_path / "datamine" / version
    cached_file = cached_path / "map.blkx"
    (cache_version_path / cached_path).mkdir(parents=True)
    (cache_version_path / cached_file).write_text("{}", encoding="utf-8")
    (cache_version_path / ".warthog_datamine_manifest.json").write_text(
        json.dumps(
            {
                "paths": [cached_path.as_posix()],
                "files": [cached_file.as_posix()],
            }
        ),
        encoding="utf-8",
    )
    replay_manager_service = SimpleNamespace(
        loaded_replays={"replay": SimpleNamespace(start_time=datetime(2025, 1, 15))},
        _raw_replay_dir_path=tmp_path,
        discover_raw_replay_files=lambda _: {},
    )

    orchestrator = create_orchestrator(
        tmp_path,
        versions=None,
        processor=existing_processor,
        release_datetimes_path=release_datetimes_path,
        replay_manager_service=replay_manager_service,
    )
    orchestrator._data_processors.append(cached_processor)
    fake_git = orchestrator._git_repository_client
    (tmp_path / "datamine" / DataGrabberOrchestrator._TAG_RELEASE_DATETIMES_NAME).write_text(
        json.dumps(
            {
                "repository_url": orchestrator._repository_url,
                "tags": {
                    version: "2025-01-01T00:00:00",
                    "future-version": "2025-02-01T00:00:00",
                },
            }
        ),
        encoding="utf-8",
    )

    orchestrator.run_orchestrator()

    assert existing_processor.processed_versions == []
    assert cached_processor.processed_versions == [version]
    assert cached_processor.processed_repository_paths == [cache_version_path]
    assert fake_git.cloned_sparse_paths == []
    assert fake_git.checked_out_versions == []
    assert json.loads(release_datetimes_path.read_text(encoding="utf-8")) == {
        version: "2025-01-01 00:00:00"
    }
