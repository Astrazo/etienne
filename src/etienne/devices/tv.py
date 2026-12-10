from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, validate_call

from ..integrations import HomeAssistantClient, JellyfinClient
from .models import TvState

TVApp = Literal["disney", "netflix", "crunchyroll", "youtube"]
TVKey = Literal[
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "DPAD_CENTER", "BACK", "HOME"
]
TVText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SeasonNumber = Annotated[int, Field(ge=0)]

APP_ACTIVITIES: dict[TVApp, str] = {
    "disney": "https://www.disneyplus.com",
    "netflix": "netflix://",
    "crunchyroll": "com.crunchyroll.crunchyroid",
    "youtube": "https://www.youtube.com",
}


class TV:
    def __init__(
        self,
        device_id: str,
        ha_client: HomeAssistantClient,
        ha_entity_id,
        *,
        display_name: str | None = None,
        ha_remote_entity_id: str | None = None,
        jellyfin_client: JellyfinClient | None = None,
        jellyfin_device_id: str | None = None,
    ):
        self.device_id = device_id
        self.display_name = display_name or device_id.replace("_", " ").title()
        self.ha_client = ha_client
        self.ha_entity_id = ha_entity_id
        self.ha_remote_entity_id = ha_remote_entity_id
        self.jellyfin_client = jellyfin_client
        self.jellyfin_device_id = jellyfin_device_id

    async def get_state(self) -> TvState:
        """Read Home Assistant's latest known TV state."""
        if self.ha_entity_id is None:
            raise NotImplementedError(
                "TV state reading requires a Home Assistant entity"
            )

        # Fetch and validate the media-player observation.
        response = await self.ha_client.get_state(self.ha_entity_id)
        return TvState.model_validate(response)

    @validate_call
    async def send_key(self, command: TVKey) -> None:
        """Navigate the selected TV when the user asks for a remote button press.

        Args:
            command (TVKey): Use a D-pad direction, DPAD_CENTER to select, BACK, or HOME.

        Raises:
            NotImplementedError: The TV has no Home Assistant remote entity configured.
        """

        if self.ha_remote_entity_id:
            # Send the key to the Android TV Remote entity.
            await self.ha_client.call_service(
                "remote",
                "send_command",
                {"entity_id": self.ha_remote_entity_id, "command": command},
            )
        else:
            raise NotImplementedError(
                "The HA remote entity id is required to send key commands, and has not been provided." \
                "No call to the TV has been made."
            )

    @validate_call
    async def open_app(self, app: TVApp) -> None:
        """Launch a supported app when the user asks to open it on the selected TV.

        Args:
            app (TVApp): App shortcut: disney, netflix, crunchyroll, or youtube.

        Raises:
            NotImplementedError: The TV has no Home Assistant remote entity configured.
        """
        
        if self.ha_remote_entity_id is None:
            raise NotImplementedError(
                "TV commands require a Home Assistant remote entity, and has not been provided." \
                "No call to the TV has been made."
            )

        # Grab the activity url
        activity_url = APP_ACTIVITIES[app]

        # Pass the activity to Android TV Remote.
        await self.ha_client.call_service(
            "remote",
            "turn_on",
            {"entity_id": self.ha_remote_entity_id, "activity": activity_url},
        )

    @validate_call
    async def search_on_jellyfin(self, title: TVText) -> list[dict]:
        """Search Jellyfin when the user wants to find or play a title.

        Args:
            title (TVText): Movie, series, or episode title. For a numbered episode,
                search by series title, then call list_jellyfin_episodes.

        Raises:
            NotImplementedError: Jellyfin is not configured.

        Returns:
            list[dict]: Matches with IDs, titles, types, and available metadata.
                An empty list means no matches.
        """
        if self.jellyfin_client is None:
            raise NotImplementedError("Jellyfin is not configured")
        items = await self.jellyfin_client.search(title)
        return [item.model_dump(mode="json", exclude_none=True) for item in items]

    @validate_call
    async def play_on_jellyfin(self, item_id: UUID) -> str:
        """Request playback on the selected TV once the movie or episode is identified.

        Args:
            item_id (UUID): The matching movie or episode ID from search_jellyfin
                or list_jellyfin_episodes. Ask the user if several matches fit.

        Raises:
            NotImplementedError: Jellyfin playback is not configured for this TV.
            JellyfinSessionUnavailable: No unique active Jellyfin session matches this TV.

        Returns:
            str: Confirmation that Jellyfin accepted the playback request.
        """
        if self.jellyfin_client is None or self.jellyfin_device_id is None:
            raise NotImplementedError("Jellyfin playback is not configured for this TV")

        # Submit playback to the mapped Jellyfin device.
        await self.jellyfin_client.play(self.jellyfin_device_id, item_id)
        return "Jellyfin playback request submitted."

    def get_tools(self) -> list[Callable]:
        """Expose the operations configured for this TV to the assistant."""
        return [
            self.send_key,
            self.open_app,
            self.search_on_jellyfin,
            self.play_on_jellyfin
        ]
