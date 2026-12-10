from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from ...devices.tv import TV, SeasonNumber, TVApp, TVKey, TVText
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
    except JellyfinSessionUnavailable as error:
        raise HTTPException(409, str(error)) from error
    except (httpx.HTTPError, ValidationError) as error:
        raise HTTPException(
            502, f"Could not complete TV request through {service}"
        ) from error


@tv_router.get("/{device_id}/state")
async def get_state(tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        return await tv.get_state()


@tv_router.post("/{device_id}/remote/key")
async def send_key(command: TVKey, tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        await tv.send_key(command)
    return {"status": "submitted"}


@tv_router.post("/{device_id}/remote/activity")
async def open_activity(app: TVText, tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        await tv.open_app(app)
    return {"status": "submitted"}


@tv_router.post("/{device_id}/{app}/open")
async def open_app(app: TVApp, tv: TVDependency):
    with tv_service_errors("Home Assistant"):
        await tv.open_app(app)
    return {"status": "ok"}


@tv_router.get("/{device_id}/jellyfin/search")
async def search_jellyfin(title: TVText, tv: TVDependency):
    with tv_service_errors("Jellyfin"):
        return await tv.search_on_jellyfin(title)


@tv_router.get("/{device_id}/jellyfin/series/{series_id}/episodes")
async def list_jellyfin_episodes(
    series_id: UUID, season: SeasonNumber, tv: TVDependency
):
    with tv_service_errors("Jellyfin"):
        return await tv.list_jellyfin_episodes(series_id, season)


@tv_router.post("/{device_id}/jellyfin/play/{item_id}")
async def play_jellyfin(item_id: UUID, tv: TVDependency):
    with tv_service_errors("Home Assistant or Jellyfin"):
        message = await tv.play_on_jellyfin(item_id)
    return {"status": "submitted", "message": message}
