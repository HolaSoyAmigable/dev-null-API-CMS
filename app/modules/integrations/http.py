"""Tiny JSON-over-HTTP transport shared by the integration clients (replaceable in tests).

Un único `httpx.AsyncClient` con keep-alive evita abrir una conexión (y un handshake TLS)
por cada evento reenviado o llamada al generador. Se crea de forma perezosa, se vincula al
event loop en curso y se cierra con `close_client()` al apagar la API o el worker.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.core.config import get_settings

Response = tuple[int, Any]
Requester = Callable[[str, str, dict[str, Any] | None, dict[str, str] | None], Awaitable[Response]]

_client: httpx.AsyncClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def _get_client() -> httpx.AsyncClient:
    global _client, _client_loop
    loop = asyncio.get_running_loop()
    # Un cliente pertenece a un solo event loop (en tests cada caso puede tener el suyo).
    if _client is None or _client.is_closed or _client_loop is not loop:
        _client = httpx.AsyncClient(limits=httpx.Limits(max_keepalive_connections=10))
        _client_loop = loop
    return _client


async def close_client() -> None:
    """Close the shared HTTP client (idempotent)."""
    global _client, _client_loop
    client, _client, _client_loop = _client, None, None
    if client is not None and not client.is_closed:
        await client.aclose()


async def _http_request(
    method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None
) -> Response:
    timeout = get_settings().INTEGRATION_TIMEOUT_SECONDS
    response = await _get_client().request(method, url, json=body, headers=headers, timeout=timeout)
    try:
        data: Any = response.json()
    except ValueError:
        data = None
    return response.status_code, data


# Reemplazable en tests.
requester: Requester = _http_request


async def request(
    method: str,
    url: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Response:
    return await requester(method, url, body, headers)
