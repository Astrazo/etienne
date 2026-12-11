"""Search a Jellyfin library and submit playback to a connected client."""

from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, TypeAdapter


# Represents one library result
class JellyfinItem(BaseModel):
    id: UUID = Field(validation_alias="Id")
    name: str = Field(validation_alias="Name")
    type: str = Field(validation_alias="Type")
    year: int | None = Field(default=None, validation_alias="ProductionYear")
    series: str | None = Field(default=None, validation_alias="SeriesName")
    season: int | None = Field(default=None, validation_alias="ParentIndexNumber")
    episode: int | None = Field(default=None, validation_alias="IndexNumber")


# Library endpoints return an object with an Items array.
class JellyfinItems(BaseModel):
    items: list[JellyfinItem] = Field(validation_alias="Items")


class JellyfinSession(BaseModel):
    session_id: str = Field(validation_alias="Id")  # Jellyfin Session ID
    device_id: str = Field(validation_alias="DeviceId")  # TV ID
    is_active: bool = Field(default=False, validation_alias="IsActive")
    supports_remote_control: bool = Field(
        default=False, validation_alias="SupportsRemoteControl"
    )
    playable_media_types: list[str] = Field(
        default_factory=list, validation_alias="PlayableMediaTypes"
    )


# Exception to raise if session not valid
class JellyfinSessionUnavailable(Exception):
    """A TV has no uniquely identifiable Jellyfin playback session."""


class JellyfinClient:
    def __init__(self, url: str, token: str):
        # Jellyfin uses the caller identity to create the controlling session.
        authorization = (
            'MediaBrowser Client="Etienne", Device="Etienne", DeviceId="etienne", '
            f'Version="1", Token="{token}"'
        )
        self.client = httpx.AsyncClient(
            base_url=url, headers={"Authorization": authorization}
        )

    async def search(self, title: str) -> list[JellyfinItem]:
        """Search video items in the authenticated user's library.

        Args:
            title (str): _description_

        Returns:
            list[JellyfinItem]: _description_
        """
        response = await self.client.get(
            "Items",
            params={
                "searchTerm": title,
                "includeItemTypes": "Movie,Series,Episode",
                "recursive": "true",
                "limit": 20,
            },
        )
        response.raise_for_status()
        return JellyfinItems.model_validate_json(response.content).items

    async def list_episodes(
        self, series_id: UUID, season: int | None = None
    ) -> list[JellyfinItem]:
        """List available episodes for a series, optionally limited to a season."""

        # Omit the season parameter to look across the whole series.
        params: dict[str, str | int] = {"isMissing": "false"}
        if season is not None:
            params["season"] = season

        # Fetch episodes from the matched series.
        response = await self.client.get(
            f"Shows/{series_id.hex}/Episodes",
            params=params,
        )
        response.raise_for_status()
        return JellyfinItems.model_validate_json(response.content).items

    async def play(self, device_id: str, item_id: UUID) -> None:
        """Find the current controllable video session for this configured device.

        Args:
            device_id (str): The ID of the device (most likely a TV)
            item_id (UUID): The item ID of the show/movie on the Jellyfin server

        Raises:
            JellyfinSessionUnavailable: _description_
        """

        # Ask for all active sessions
        response = await self.client.get("Sessions", params={"deviceId": device_id})
        response.raise_for_status()

        # PArse into a list of Jellyfin Sessions
        sessions = TypeAdapter(list[JellyfinSession]).validate_json(response.content)

        # Find the correct session
        matches = []
        for session in sessions:
            if (
                session.device_id == device_id  # same device ID
                and session.is_active  # session is active
                and session.supports_remote_control  # session supports remote control
                and "Video"
                in session.playable_media_types  # session supports video playback
            ):
                matches.append(session)

        # If for some reason multiple sessions came back as matches, raise because that's lame
        if len(matches) != 1:
            raise JellyfinSessionUnavailable(
                "Expected one active, controllable Jellyfin session for this TV"
            )

        # Submit playback using the current session ID rather than storing it.
        session_id = quote(matches[0].session_id, safe="")
        response = await self.client.post(
            f"Sessions/{session_id}/Playing",
            params={"playCommand": "PlayNow", "itemIds": item_id.hex},
        )
        response.raise_for_status()

    async def close(self) -> None:
        await self.client.aclose()
