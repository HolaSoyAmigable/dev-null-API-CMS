"""Client for the static-sites-generator API.

Contrato real del servicio (su `openapi.yaml` describe más de lo que implementa):
- `POST /pages` es un *upsert por slug*: si el slug existe, recompila la misma página.
  Con `async_mode=false` responde 201 con el build terminado. Lo usamos para publicar
  y también para reflejar las ediciones de un post ya publicado.
- No existen `/publish` ni `/archive`. Archivar se intenta de forma tolerante: si el
  servicio responde 404/405/501 se anota y el estado se guarda solo en este CMS.

Política de errores: se reintentan solo fallos de red y 5xx (con backoff); un 4xx es
definitivo. Cada llamada queda en `webhook_log` y nunca bloquea al administrador.
"""

import asyncio
import hashlib
import json
import logging
import uuid
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.db import async_session_factory
from app.modules.integrations import http
from app.modules.integrations.markdown_blocks import markdown_to_blocks
from app.modules.integrations.models import StaticPage
from app.modules.posts import repository as posts_repository
from app.modules.posts.models import Post
from app.modules.revalidation.models import WebhookLog

logger = logging.getLogger(__name__)

_NAMESPACE = uuid.UUID("6f1b6a54-3c1e-5d0e-9a53-0d3e7a2f41c8")
CONTENT_TYPE = "DEV_BLOG"
_UNSUPPORTED = (404, 405, 501)


def document_uuid(post_id: int) -> uuid.UUID:
    """Stable uuid for a post (the external APIs identify documents by uuid)."""
    return uuid.uuid5(_NAMESPACE, f"devnull:post:{post_id}")


def build_payload(post: Post) -> dict[str, Any]:
    doc = document_uuid(post.id)
    return {
        "document_id": str(doc),
        "slug": post.slug,
        "content_type": CONTENT_TYPE,
        "frozen_template": {
            "layout_structure": ["HEADING", "PARAGRAPH", "CODE", "IMAGE", "QUOTE"],
            "metadata_contract": {"title": "string", "excerpt": "string", "tags": "list"},
            "allow_published_edit": True,
        },
        "canvas_blocks": markdown_to_blocks(post.content_md, doc),
        "metadata_values": {
            "title": post.title,
            "excerpt": post.excerpt,
            "published_at": post.published_at.isoformat() if post.published_at else None,
            "tags": [tag.name for tag in post.tags],
            "category": post.category.name if post.category else None,
        },
        "engine_hint": "astro",
        "async_mode": False,
    }


def payload_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _base_url() -> str | None:
    url = get_settings().STATIC_GEN_URL
    return url.rstrip("/") if url else None


def _retryable(status: int | None) -> bool:
    return status is None or status >= 500


async def _call(
    method: str, url: str, body: dict[str, Any] | None, ok: tuple[int, ...]
) -> tuple[int | None, Any, int]:
    """Request with retries on network errors and 5xx; return (status, data, attempts)."""
    settings = get_settings()
    status: int | None = None
    data: Any = None
    attempts = 0
    for attempt in range(settings.REVALIDATE_MAX_ATTEMPTS):
        attempts = attempt + 1
        try:
            status, data = await http.request(method, url, body)
        except httpx.HTTPError as exc:
            logger.warning("Static generator call failed: %s", type(exc).__name__)
            status, data = None, None
        if status in ok or not _retryable(status):
            break
        if attempts < settings.REVALIDATE_MAX_ATTEMPTS:
            await asyncio.sleep(settings.REVALIDATE_BACKOFF_SECONDS * (2**attempt))
    return status, data, attempts


async def _log(target: str, label: str, status: int | None, attempts: int) -> None:
    async with async_session_factory() as session:
        session.add(WebhookLog(target=target, paths=[label], status_code=status, attempts=attempts))
        await session.commit()


async def sync_publish(post_id: int) -> None:
    """Create or update the static page of a published post (idempotent)."""
    base = _base_url()
    if base is None:
        return
    async with async_session_factory() as session:
        post = await posts_repository.get(session, post_id)
        if post is None or post.status != "published":
            return
        payload = build_payload(post)
        digest = payload_hash(payload)
        row = await session.get(StaticPage, post_id)
        if row is not None and row.status == "published" and row.payload_hash == digest:
            return  # el contenido no cambió desde el último envío

        status, data, attempts = await _call("POST", f"{base}/pages", payload, (200, 201, 202))
        await _log(f"{base}/pages", f"post:{post_id}:upsert", status, attempts)
        if status not in (200, 201, 202) or not isinstance(data, dict) or "page_id" not in data:
            return

        done = status in (200, 201)  # 202 = compilación asíncrona aún en curso
        if row is None:
            row = StaticPage(post_id=post_id, page_id=str(data["page_id"]))
            session.add(row)
        row.page_id = str(data["page_id"])
        row.status = "published" if done else "generating"
        row.payload_hash = digest if done else None
        await session.commit()


async def sync_archive(post_id: int) -> None:
    """Archive the generated page when the post stops being public."""
    base = _base_url()
    if base is None:
        return
    async with async_session_factory() as session:
        row = await session.get(StaticPage, post_id)
        if row is None or row.status == "archived":
            return
        url = f"{base}/pages/{row.page_id}/archive"
        status, _, attempts = await _call("POST", url, None, (200,))
        if status in _UNSUPPORTED:
            await _log(url, f"post:{post_id}:archive-unsupported", status, attempts)
        elif status == 200:
            await _log(url, f"post:{post_id}:archive", status, attempts)
        else:
            await _log(url, f"post:{post_id}:archive-failed", status, attempts)
            return  # fallo transitorio: se conserva el estado para poder reintentar
        row.status = "archived"
        row.payload_hash = None  # al republicar se recompila siempre
        await session.commit()
