from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from loguru import logger
from pydantic import ValidationError

from ...devices.tv import (
    TV,
    JellyfinItemAmbiguous,
    JellyfinItemNotFound,
    JellyfinSeasonRequired,
    SeasonNumber,
    TVApp,
    TVKey,
    TVText,
)
from ...home import Home
from ...integrations.jellyfin import JellyfinSessionUnavailable

tv_router = APIRouter(prefix="/tvs", tags=["TVs"])


def get_tv(device_id: str, request: Request) -> TV:
    # Resolve Etienne's configured TV ID for all TV endpoints.
    home: Home = request.app.state.home
    tv = home.tvs.get(device_id)
    if tv is None:
        raise HTTPException(404, f"Unknown TV: {device_id}")
    return tv


TVDependency = Annotated[TV, Depends(get_tv)]


@contextmanager
def tv_service_errors(service: str) -> Generator[None]:
    """Translate device operation failures into HTTP errors."""
    try:
        yield
    except NotImplementedError as error:
        raise HTTPException(503, str(error)) from error
    except JellyfinSeasonRequired as error:
        raise HTTPException(422, str(error)) from error
    except JellyfinItemNotFound as error:
        raise HTTPException(404, str(error)) from error
    except JellyfinItemAmbiguous as error:
        raise HTTPException(409, str(error)) from error
    except JellyfinSessionUnavailable as error:
        raise HTTPException(409, str(error)) from error
    except (httpx.HTTPError, ValidationError) as error:
        # Log the upstream failure while keeping request details out of the API response.
        details = str(error)
        if isinstance(error, ValidationError):
            details = str(error.errors(include_input=False, include_context=False))
        logger.warning(
            "{} TV request failed ({}): {}", service, type(error).__name__, details
        )
        raise HTTPException(
            502, f"Could not complete TV request through {service}"
        ) from error


@tv_router.post("/{device_id}/turn_off")
async def turn_on(tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        return await tv.turn_on()


@tv_router.post("/{device_id}/turn_on")
async def turn_off(tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        return await tv.turn_off()


@tv_router.post("/{device_id}/remote/key")
async def send_key(command: TVKey, tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        await tv.send_key(command)
    return {"status": "submitted"}


@tv_router.post("/{device_id}/{app}/open")
async def open_app(app: TVApp, tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        await tv.open_app(app)
    return {"status": "ok"}


@tv_router.get("/{device_id}/jellyfin/search")
async def search_jellyfin(
    title: TVText,
    tv: TVDependency,
    season: SeasonNumber | None = None,
    episode: int | None = None,
) -> UUID:
    with tv_service_errors("Jellyfin"):
        return await tv._search_on_jellyfin(title, season=season, episode=episode)


@tv_router.get("/{device_id}/jellyfin/series/{series_id}/episodes")
async def list_jellyfin_episodes(
    series_id: UUID, season: SeasonNumber, tv: TVDependency
):
    with tv_service_errors("Jellyfin"):
        return await tv.list_jellyfin_episodes(series_id, season)


@tv_router.post("/{device_id}/jellyfin/play")
async def play_jellyfin(
    title: TVText,
    tv: TVDependency,
    season: SeasonNumber | None = None,
    episode: int | None = None,
):
    with tv_service_errors("Home Assistant or Jellyfin"):
        message = await tv.play_on_jellyfin(title, season, episode)
    return {"status": "submitted", "message": message}
