from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.common.configuration.validators import Validators
from src.common.utilities import get_root_directory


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
