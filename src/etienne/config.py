"""Load local device configuration from TOML."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class LightConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ha_entity_id: str = Field(min_length=1)
    display_name: str | None = None


class LightGroupConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = None
    devices: dict[str, LightConfig] = Field(default_factory=dict)


class SpeakerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    spotify_id: str = Field(min_length=1)
    display_name: str | None = None


class TVConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ha_entity_id: str | None = None
    ha_remote_entity_id: str | None = Field(
        default=None, pattern=r"^remote\.[a-z0-9_]+$"
    )
    adb_host: str | None = Field(default=None, min_length=1)
    adb_port: int = Field(default=5555, ge=1, le=65535)
    jellyfin_device_id: str | None = Field(default=None, min_length=1)
    display_name: str | None = None


class JellyfinConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)


class HomeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    home_assistant_url: str
    jellyfin: JellyfinConfig | None = None
    lights: dict[str, LightGroupConfig] = Field(default_factory=dict)
    speakers: dict[str, SpeakerConfig] = Field(default_factory=dict)
    tvs: dict[str, TVConfig] = Field(default_factory=dict)


def load_config(path: Path = Path("config.toml")) -> HomeConfig:
    """Read configuration relative to the working directory by default."""
    try:
        with path.open("rb") as config_file:
            data = tomllib.load(config_file)
    except FileNotFoundError:
        raise FileNotFoundError(f"Missing required {path} file") from None

    return HomeConfig.model_validate(data)
