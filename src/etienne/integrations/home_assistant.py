"""Home assistant client.  Requires running VM.

Returns:
    _type_: _description_
"""

import httpx
from loguru import logger


class HomeAssistantClient:
    def __init__(self, url: str, token: str):
        self.client = httpx.AsyncClient(
            base_url=url,
            headers={
                "Authorization": f"Bearer {token}",
            },
        )

    async def check_connection(self) -> None:
        """Log whether the authenticated Home Assistant API responds at startup."""
        try:
            response = await self.client.get("/api/", timeout=3.0)
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            logger.warning(
                "Home Assistant startup check returned HTTP {}",
                error.response.status_code,
            )
        except httpx.RequestError as error:
            logger.warning("Could not reach Home Assistant at startup: {}", error)
        else:
            logger.info("Home Assistant API is reachable")

    async def get_state(self, entity_id: str) -> dict:
        """Read HA's latest known entity state, without forcing a device refresh.

        Returns the raw state envelope: entity_id, state, attributes,
        timestamps and context. Each device validates its own attributes.
        """
        response = await self.client.get(f"/api/states/{entity_id}")
        response.raise_for_status()
        return response.json()

    async def call_service(
        self,
        domain: str,
        service: str,
        data: dict,
    ):
        """Call a service through HA.

        Args:
            domain (str): _description_
            service (str): _description_
            data (dict): _description_
        """
        response = await self.client.post(
            f"/api/services/{domain}/{service}",
            json=data,
        )
        response.raise_for_status()

    async def close(self):
        await self.client.aclose()
