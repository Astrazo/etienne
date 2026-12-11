import asyncio
from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID
from loguru import logger

from pydantic import Field, StringConstraints, validate_call

from ..integrations import HomeAssistantClient, JellyfinClient
from ..integrations.adb import AdbClient
from ..integrations.jellyfin import JellyfinSessionUnavailable
from .models import TvState

TVApp = Literal["disney", "netflix", "crunchyroll", "youtube", "jellyfin"]
TVKey = Literal[
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "DPAD_CENTER", "BACK", "HOME"
]
TVText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SeasonNumber = Annotated[int, Field(ge=0)]

APP_PACKAGES: dict[str, str] = {
    "disney": "com.disney.disneyplus",
    "netflix": "com.netflix.ninja",
    "crunchyroll": "com.crunchyroll.crunchyroid",
    "youtube": "com.google.android.youtube.tv",
    "jellyfin": "org.jellyfin.androidtv",
}
STARTUP_ATTEMPTS = 10
STARTUP_POLL_SECONDS = 1


class JellyfinItemNotFound(LookupError):
    """No library item matches the playback request."""


class JellyfinItemAmbiguous(LookupError):
    """More than one library item matches the playback request."""


class JellyfinSeasonRequired(ValueError):
    """An episode number was supplied without its season number."""


class TV:
    def __init__(
        self,
        device_id: str,
        ha_client: HomeAssistantClient,
        ha_entity_id,
        *,
        display_name: str | None = None,
        ha_remote_entity_id: str | None = None,
        adb_client: AdbClient | None = None,
        jellyfin_client: JellyfinClient | None = None,
        jellyfin_device_id: str | None = None,
    ):
        self.device_id = device_id
        self.display_name = display_name or device_id.replace("_", " ").title()
        self.ha_client = ha_client
        self.ha_entity_id = ha_entity_id
        self.ha_remote_entity_id = ha_remote_entity_id
        self.adb_client = adb_client
        self.jellyfin_client = jellyfin_client
        self.jellyfin_device_id = jellyfin_device_id

    async def get_state(self) -> TvState:
        """Read the TV's latest known state from Android TV Remote."""
        if self.ha_remote_entity_id is None:
            raise NotImplementedError(
                "TV state reading requires a Home Assistant remote entity"
            )

        # Fetch and validate the Home Assistant observation.
        response = await self.ha_client.get_state(self.ha_remote_entity_id)
        return TvState.model_validate(response)

    async def turn_on(self) -> None:
        """Turn on this TV."""
        await self.ha_client.call_service(
            "remote",
            "turn_on",
            {"entity_id": self.ha_remote_entity_id},
        )
        return f"{self.display_name} turned on successfully."

    async def turn_off(self) -> None:
        """Turn on this TV."""
        await self.ha_client.call_service(
            "remote",
            "turn_off",
            {"entity_id": self.ha_remote_entity_id},
        )
        return f"{self.display_name} turned off successfully."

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
                "The HA remote entity id is required to send key commands, and has not been provided."
                "No call to the TV has been made."
            )

    @validate_call
    async def open_app(self, app: TVText) -> None:
        """Wait for the selected TV to report on, then launch an app over ADB.

        Args:
            app (TVText): App shortcut such as netflix, youtube, or jellyfin.

        Raises:
            NotImplementedError: The TV's remote or ADB connection is not configured.
            TimeoutError: The TV did not report that it was on.
        """
        # Check launch support and resolve the app package before waking the TV.
        if self.ha_remote_entity_id is None:
            raise NotImplementedError(
                "Launching a TV activity requires a Home Assistant remote entity"
            )

        if self.adb_client is None:
            raise NotImplementedError(f"ADB is not configured for {self.display_name}")

        package = APP_PACKAGES[app]

        # Power on without an activity, then wait for the remote to confirm it.
        observation = await self.get_state()
        if observation.state != "on":
            await self.ha_client.call_service(
                "remote",
                "turn_on",
                {"entity_id": self.ha_remote_entity_id},
            )
            await self._wait_until_on()

        # Ask Android to launch the TV activity for the package.
        await self.adb_client.open_app(package)

    async def _wait_until_on(self) -> None:
        """Poll the remote power state until the TV reports on."""
        for attempt in range(STARTUP_ATTEMPTS):
            if attempt > 0:
                await asyncio.sleep(STARTUP_POLL_SECONDS)
            observation = await self.get_state()
            if observation.state == "on":
                logger.info("The TV is now on.")
                return

        raise TimeoutError(
            "The TV did not report that it was on before launching the app"
        )

    async def _search_on_jellyfin(
        self,
        title: TVText,
        season: SeasonNumber | None = None,
        episode: int | None = None,
    ) -> UUID:
        """Resolve a movie, series, or episode title to a single Jellyfin item ID.

        Args:
            title (TVText): Movie, series, or episode title.
            season (int | None): Match episodes in this season when provided.
            episode (int | None): Match this episode number within the supplied season.

        Raises:
            JellyfinSeasonRequired: An episode number was given without a season.
            NotImplementedError: Jellyfin is not configured.
            JellyfinItemNotFound: No item matches the title and optional numbers.
            JellyfinItemAmbiguous: More details are needed to select an item.
        """
        # Validate the request before searching the library.
        if episode is not None and season is None:
            raise JellyfinSeasonRequired(
                "Specify a season when requesting an episode number."
            )
        if self.jellyfin_client is None:
            raise NotImplementedError("Jellyfin is not configured")

        # Run a raw search on the title in Jellyfin
        items = await self.jellyfin_client.search(title)

        # If a season is supplied, only keep series and episodes
        if season is not None:
            items = [item for item in items if item.type in ("Series", "Episode")]

        # Check for any exact matches, and if there is, reduce items down to that
        requested_title = title.strip().casefold()
        exact_matches = [
            item for item in items if item.name.casefold() == requested_title
        ]
        if exact_matches:
            items = exact_matches

        # If the season is provided, find all candidates for this season
        if season is not None:
            item_ids: set[UUID] = set()
            for item in items:
                if item.type == "Series":
                    candidates = await self.jellyfin_client.list_episodes(
                        item.id, season
                    )
                else:
                    candidates = [item]

                # COnfirm each andidate is valid, and add to potential list
                for candidate in candidates:
                    if candidate.season != season:
                        continue
                    if episode is not None and candidate.episode != episode:
                        continue
                    item_ids.add(candidate.id)
        # IF season is none, we can't filter by anything so just build the set of ids
        else:
            item_ids = {item.id for item in items}

        # Resolve exactly one item before attempting playback.
        if not item_ids:
            raise JellyfinItemNotFound(f"No Jellyfin item matches {title!r}.")
        if len(item_ids) > 1:
            raise JellyfinItemAmbiguous(
                f"Multiple Jellyfin items match {title!r}. Please specify a more "
                "specific title or the season and episode number."
            )

        # If all cheks pass, take the item id and return it
        return item_ids.pop()

    @validate_call
    async def play_on_jellyfin(
        self,
        title: TVText,
        season: SeasonNumber | None = None,
        episode: int | None = None,
    ) -> str:
        """Play a Jellyfin title or an item with a known ID.

        Args:
            title (str): A title to search for.
            season (int | None): The season number when searching by title.
            episode (int | None): The episode number when searching by title.

        Raises:
            NotImplementedError: Jellyfin playback is not configured for this TV.
            JellyfinSeasonRequired: An episode number was given without a season.
            JellyfinItemNotFound: No item matches the request.
            JellyfinItemAmbiguous: More details are needed to select an item.

        Returns:
            str: Confirmation that Jellyfin accepted the playback request.
        """
        # Check both the server connection and the TV's playback target.
        if self.jellyfin_client is None:
            raise NotImplementedError("Jellyfin server is not configured")
        if self.jellyfin_device_id is None:
            raise NotImplementedError(
                f"Set jellyfin_device_id for {self.display_name} to enable Jellyfin playback"
            )

        # Resolve a title before waking the TV.
        item_id = await self._search_on_jellyfin(title, season, episode)

        # Open Jellyfin if needed and allow time for its session to connect.
        observation = await self.get_state()
        attempts = 1
        if (
            observation.state in ("off", "standby")
            or observation.attributes.app_name != APP_PACKAGES["jellyfin"]
        ):
            await self.open_app("jellyfin")
            attempts = STARTUP_ATTEMPTS

        # Wait for a usable session after waking. A missing session means no play
        # command was sent, so only that failure is safe to retry here.
        for attempt in range(1, attempts + 1):
            try:
                await self.jellyfin_client.play(self.jellyfin_device_id, item_id)
            except JellyfinSessionUnavailable:
                if attempt == attempts:
                    raise
                await asyncio.sleep(STARTUP_POLL_SECONDS)
            else:
                break

        return "Jellyfin playback request submitted."

    def get_tools(self) -> list[Callable]:
        """Expose the operations configured for this TV to the assistant."""
        return [
            self.get_state,
            self.send_key,
            self.open_app,
            self._search_on_jellyfin,
            self.play_on_jellyfin,
        ]
