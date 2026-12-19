from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from src.common.configuration.validators import Validators
from src.common.utilities import get_root_directory


class DataGrabberOrchestratorConfig(BaseModel):
    """Configuration shared by versioned datamine processors."""

    model_config = ConfigDict(validate_default=True)

    working_directory_path: Path = Field(
        description="Working directory for cloning and processing the datamine repository.",
        default=get_root_directory() / "temp",
    )

    @field_validator("working_directory_path")
    @classmethod
    def ensure_working_directory_exists(cls, value: Path) -> Path:
        return Validators.directory_absolute_validator(
            Validators.create_directory_validator(value)
        )

    repository_url: HttpUrl = Field(
        description="URL of the War Thunder datamine repository",
        default=HttpUrl("https://github.com/gszabi99/War-Thunder-Datamine"),
    )

    game_versions: list[str] = Field(
        description="Optional explicit list of game versions to process.",
        default=[],
    )

    datamine_data_directory_path: Path = Field(
        description="Directory for cached raw datamine files, organized by version.",
        default=get_root_directory() / "data" / "datamine_data",
    )

    @field_validator("datamine_data_directory_path")
    @classmethod
    def ensure_datamine_data_directory_exists(cls, value: Path) -> Path:
        return Validators.directory_absolute_validator(
            Validators.create_directory_validator(value)
        )

    store_datamine_data: bool = Field(
        description="Whether to cache raw datamined files locally.",
        default=True,
    )

    skip_stored_datamine_data: bool = Field(
        description="Whether to ignore a complete local Datamine cache.",
        default=False,
    )

    game_version_release_datetimes_file_path: Path = Field(
        description="Shared map of game versions to release datetimes.",
        default=get_root_directory()
        / "data"
        / "vehicle_data"
        / "game_version_release_datetimes.json",
    )

    @field_validator("game_version_release_datetimes_file_path")
    @classmethod
    def ensure_release_datetime_file_exists(cls, value: Path) -> Path:
        Validators.create_directory_validator(value.parent)
        if not value.exists():
            value.write_text("{}", encoding="utf-8")
        return value


class VehicleDataProcessorConfig(BaseModel):
    """Configuration for processing vehicle data."""

    model_config = ConfigDict(validate_default=True)

    processed_data_directory_path: Path = Field(
        description="Directory for processed vehicle data files.",
        default=get_root_directory()
        / "data"
        / "vehicle_data"
        / "processed_vehicle_data",
    )

    @field_validator("processed_data_directory_path")
    @classmethod
    def ensure_processed_data_directory_exists(cls, value: Path) -> Path:
        return Validators.create_directory_validator(value)

    hangar_blkx_file_path: Path = Field(
        description="Datamined hangar.blkx path relative to the repository root.",
        default=Path("aces.vromfs.bin_u") / "config" / "hangar.blkx",
    )
    unittags_blkx_file_path: Path = Field(
        description="Datamined unittags.blkx path relative to the repository root.",
        default=Path("char.vromfs.bin_u") / "config" / "unittags.blkx",
    )
    wpcost_blkx_file_path: Path = Field(
        description="Datamined wpcost.blkx path relative to the repository root.",
        default=Path("char.vromfs.bin_u") / "config" / "wpcost.blkx",
    )
    units_csv_file_path: Path = Field(
        description="Datamined units.csv path relative to the repository root.",
        default=Path("lang.vromfs.bin_u") / "lang" / "units.csv",
    )


class MapDataProcessorConfig(BaseModel):
    """Configuration for processing versioned map and mission metadata."""

    model_config = ConfigDict(validate_default=True)

    processed_data_directory_path: Path = Field(
        description="Directory for processed map metadata files.",
        default=get_root_directory() / "data" / "map_data" / "processed_map_data",
    )

    @field_validator("processed_data_directory_path")
    @classmethod
    def ensure_processed_data_directory_exists(cls, value: Path) -> Path:
        return Validators.create_directory_validator(value)

    map_files_directory_path: Path = Field(
        description="Datamined map-level directory relative to the repository root.",
        default=Path("aces.vromfs.bin_u") / "levels",
    )
    mission_files_directory_path: Path = Field(
        description="Datamined tank-mission directory relative to the repository root.",
        default=Path("mis.vromfs.bin_u")
        / "gamedata"
        / "missions"
        / "cta"
        / "tanks",
    )


class WarthogDataGrabberConfig(BaseModel):
    """Configuration for the shared Datamine data grabber."""

    data_grabber_orchestrator_config: DataGrabberOrchestratorConfig = Field(
        default_factory=DataGrabberOrchestratorConfig
    )
    vehicle_data_processor_config: VehicleDataProcessorConfig = Field(
        default_factory=VehicleDataProcessorConfig
    )
    map_data_processor_config: MapDataProcessorConfig = Field(
        default_factory=MapDataProcessorConfig
    )
