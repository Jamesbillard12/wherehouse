import os
import re

from fastapi import FastAPI, Request, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Match
from starlette.types import Scope

from .cups import CupsDiscoveryProvider
from .discovery import (
    ClientDisconnected,
    ConnectionType,
    DiscoveryProvider,
    DiscoveryUnavailable,
    FakeDiscoveryProvider,
    device_payload,
    until_disconnect,
)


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


async def wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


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
            discovered = await until_disconnect(provider.discover(), wait_for_disconnect(request))
        except ClientDisconnected:
            return Response(status_code=499)
        except DiscoveryUnavailable:
            return Response(status_code=503)
        except TimeoutError:
            return Response(status_code=504)

        return [
            device_payload(device)
            for device in sorted(discovered, key=lambda device: device.name)
            if connection_type is None or device.connection_type == connection_type
        ]

    return app


def configured_provider() -> DiscoveryProvider:
    mode = os.environ.get("WHEREHOUSE_DISCOVERY_PROVIDER", "fake")
    if mode == "cups":
        return CupsDiscoveryProvider()
    if mode == "fake":
        return FakeDiscoveryProvider()
    raise ValueError("WHEREHOUSE_DISCOVERY_PROVIDER must be fake or cups")


app = create_app(configured_provider())
