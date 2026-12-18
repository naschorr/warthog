import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.common.utilities import get_root_directory
from src.common.configuration.validators import Validators
from src.replay_data_grabber.configuration import WarthogReplayDataGrabberConfig
from src.vehicle_data_grabber.configuration import WarthogVehicleDataGrabberConfig
from src.replay_data_explorer.configuration import WarthogReplayDataExplorerConfig


class LoggingConfig(BaseModel):
    """Logging configuration."""

    console_level: str = Field(default="DEBUG", description="Logging level for console output.")
    file_level: str = Field(default="DEBUG", description="Logging level for file output.")
    log_file: Path = Field(default=get_root_directory() / "logs" / "warthog.log", description="File to write logs to.")
    clear_logs_on_start: bool = Field(default=True, description="Whether to clear the log file on application start.")

    @field_validator("log_file")
    @classmethod
    def ensure_log_file_exists(cls, v: Path) -> Path:
        return Validators.create_directory_validator(v.parent)


class VehicleServiceConfig(BaseModel):
    """Configuration for the Vehicle Service."""

    model_config = ConfigDict(validate_default=True)

    processed_vehicle_data_directory_path: Path = Field(
        default=get_root_directory() / "data" / "vehicle_data" / "processed_vehicle_data",
        description="Path to the directory containing processed vehicle data files.",
    )

    @field_validator("processed_vehicle_data_directory_path")
    @classmethod
    def ensure_processed_vehicle_data_dir_exists(cls, v: Path) -> Path:
        return Validators.create_directory_validator(v)

    game_version_to_release_datetime_file_path: Path = Field(
        default=get_root_directory() / "data" / "vehicle_data" / "game_version_release_datetimes.json",
        description="Path to the JSON file mapping game versions to their release datetimes.",
    )

    @field_validator("game_version_to_release_datetime_file_path")
    @classmethod
    def ensure_game_version_file_exists(cls, v: Path) -> Path:
        # Ensure the parent directory exists and create an empty release datetime map if the file is missing.
        Validators.create_directory_validator(v.parent)
        if not v.exists():
            with open(v, "w", encoding="utf-8") as file:
                json.dump({}, file)
        return v


class MapServiceConfig(BaseModel):
    """Configuration for loading versioned map metadata."""

    model_config = ConfigDict(validate_default=True)

    processed_map_data_directory_path: Path = Field(
        default=get_root_directory() / "data" / "map_data" / "processed_map_data",
        description="Path to processed versioned map metadata.",
    )

    @field_validator("processed_map_data_directory_path")
    @classmethod
    def ensure_processed_map_data_directory_exists(cls, value: Path) -> Path:
        return Validators.create_directory_validator(value)

    game_version_to_release_datetime_file_path: Path = Field(
        default=get_root_directory()
        / "data"
        / "vehicle_data"
        / "game_version_release_datetimes.json",
        description="Path to the shared game-version release datetime map.",
    )

    @field_validator("game_version_to_release_datetime_file_path")
    @classmethod
    def ensure_release_datetime_file_exists(cls, value: Path) -> Path:
        Validators.create_directory_validator(value.parent)
        if not value.exists():
            value.write_text("{}", encoding="utf-8")
        return value


class WarthogConfig(BaseModel):
    """Main configuration for Warthog."""

    logging_config: LoggingConfig = Field(default_factory=LoggingConfig)
    vehicle_service_config: VehicleServiceConfig = Field(default_factory=VehicleServiceConfig)
    map_service_config: MapServiceConfig = Field(
        default_factory=MapServiceConfig
    )
    vehicle_data_grabber_config: WarthogVehicleDataGrabberConfig = Field(
        default_factory=WarthogVehicleDataGrabberConfig
    )
    replay_data_grabber_config: WarthogReplayDataGrabberConfig
    replay_data_explorer_config: WarthogReplayDataExplorerConfig = Field(
        default_factory=WarthogReplayDataExplorerConfig
    )
