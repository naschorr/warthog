from typing import Optional

from pydantic import Field, model_serializer, model_validator

from src.common.models.serializable_model import SerializableModel


class MovementPositionSamples(SerializableModel):
    """Columnar map-space positions in meters, indexed by movement sample."""

    x_m: list[float] = Field(default_factory=list)
    y_m: list[float] = Field(
        default_factory=list, description="Vertical position in map space"
    )
    z_m: list[float] = Field(default_factory=list)


class MovementOrientationSamples(SerializableModel):
    """Columnar canonical orientation angles in degrees."""

    yaw_deg: Optional[list[Optional[float]]] = Field(
        default=None,
        description="Clockwise from map north; unavailable samples are null",
    )
    pitch_deg: Optional[list[Optional[float]]] = None
    roll_deg: Optional[list[Optional[float]]] = None

    @model_serializer(mode="wrap")
    def serialize_available_angles(self, handler):
        return {key: value for key, value in handler(self).items() if value is not None}


class MovementSamples(SerializableModel):
    """Aligned columnar samples; the same index addresses each populated series."""

    t_ms: list[int] = Field(
        default_factory=list,
        description="Milliseconds elapsed since replay start",
    )
    position: MovementPositionSamples = Field(default_factory=MovementPositionSamples)
    orientation: Optional[MovementOrientationSamples] = None

    @model_validator(mode="after")
    def validate_series_lengths(self) -> "MovementSamples":
        sample_count = len(self.t_ms)
        position_lengths = {
            len(self.position.x_m),
            len(self.position.y_m),
            len(self.position.z_m),
        }
        if position_lengths != {sample_count}:
            raise ValueError("Movement position arrays must align with t_ms")

        if self.orientation is not None:
            for name in ("yaw_deg", "pitch_deg", "roll_deg"):
                values = getattr(self.orientation, name)
                if values is not None and len(values) != sample_count:
                    raise ValueError(
                        f"Movement orientation {name} must align with t_ms"
                    )
        return self

    @model_serializer(mode="wrap")
    def serialize_available_series(self, handler):
        return {key: value for key, value in handler(self).items() if value is not None}


class MovementTrack(SerializableModel):
    """One entity's movement during one life in a replay."""

    entity_type: str = Field(description="Vehicle category, such as ground_vehicle")
    entity_name: str = Field(description="Vehicle internal name")
    life_index: int = Field(ge=1)
    spawn_time_ms: Optional[int] = Field(
        default=None,
        description="Replay-relative spawn time when explicitly identified",
    )
    samples: MovementSamples = Field(default_factory=MovementSamples)


class PlayerMovement(SerializableModel):
    """Movement tracks attributed to one replay player."""

    coordinate_frame: str = Field(default="map_local_xyz")
    distance_unit: str = Field(default="m")
    tracks: list[MovementTrack] = Field(default_factory=list)
