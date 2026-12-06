import asyncio
import re
from collections.abc import Sequence

from fastapi import FastAPI, Request, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Match
from starlette.types import Scope

from .discovery import ConnectionType, DiscoveredDevice, DiscoveryProvider, FakeDiscoveryProvider


class DeviceJSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"


class DeviceRoute(APIRoute):
    """Match the legacy service's case and trailing-slash handling."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] == "http":
            scope = {**scope, "path": scope["path"].lower().removesuffix("/")}
        return super().matches(scope)


def parse_connection_type(value: str) -> int:
    """Preserve ASP.NET's scalar enum binding, including numeric values."""
    value = value.strip()
    if match := re.fullmatch(r"([+-]?)0*([0-9]{1,10})", value):
        number = int("".join(match.groups()))
        if -(2**31) <= number < 2**31:
            return number

    result = 0
    for name in value.split(","):
        result |= ConnectionType[name.strip()].value
    return result


class ClientDisconnected(Exception):
    pass


async def wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def discover(request: Request, provider: DiscoveryProvider) -> Sequence[DiscoveredDevice]:
    discovery = asyncio.create_task(provider.discover())
    disconnect = asyncio.create_task(wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait((discovery, disconnect), return_when=asyncio.FIRST_COMPLETED)
        if discovery in done:
            return discovery.result()
        raise ClientDisconnected
    finally:
        discovery.cancel()
        disconnect.cancel()
        await asyncio.gather(discovery, disconnect, return_exceptions=True)


def create_app(provider: DiscoveryProvider | None = None) -> FastAPI:
    provider = FakeDiscoveryProvider() if provider is None else provider
    app = FastAPI(
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        default_response_class=DeviceJSONResponse,
    )
    app.router.route_class = DeviceRoute

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        return Response(status_code=exc.status_code, headers=exc.headers)

    @app.get("/health")
    async def health():
        return {"status": "healthy", "service": "WhereHouse.DeviceService"}

    @app.get("/devices")
    async def devices(request: Request):
        values = [
            value
            for key, value in request.query_params.multi_items()
            if key.lower() == "connectiontype"
        ]
        try:
            connection_type = (
                parse_connection_type(",".join(filter(None, values))) if values else None
            )
        except KeyError:
            return Response(status_code=400)

        try:
            discovered = await discover(request, provider)
        except ClientDisconnected:
            return Response(status_code=499)

        return [
            {
                "id": device.id,
                "name": device.name,
                "connectionType": device.connection_type.name,
                "manufacturer": device.manufacturer,
                "model": device.model,
            }
            for device in sorted(discovered, key=lambda device: device.name)
            if connection_type is None or device.connection_type == connection_type
        ]

    return app


app = create_app()
