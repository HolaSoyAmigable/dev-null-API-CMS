"""Forward accepted beacon events to the metrics-navigation collector (`POST /v1/collect`).

Privacidad: nunca se envían la IP ni el User-Agent. El visitante y la sesión viajan como
los HMAC diarios que ya calcula este CMS (`metrics.service`). El reenvío es de mejor
esfuerzo: si el colector falla se registra y se descarta, sin afectar al lector.
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.modules.integrations import http
from app.modules.metrics import service as metrics_service
from app.modules.metrics.schemas import EventIn

logger = logging.getLogger(__name__)

_UTM = {"utm_source": "utm_source", "utm_medium": "utm_medium", "utm_campaign": "utm_campaign"}


def build_entry(event: EventIn, *, ip: str, user_agent: str, host: str) -> dict[str, Any] | None:
    """Translate a local beacon event into the collector's event format."""
    path = metrics_service.normalize_path(event.path)
    if path is None:
        return None
    now = datetime.now(UTC)
    visitor = metrics_service.visitor_hash(now.date(), ip, user_agent)
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "ts": now.isoformat(),
        "path": path,
        "host": host,
        "visitor": visitor,
        "session": metrics_service.session_hash(visitor, now),
    }
    if event.type == "engagement":
        entry["type"] = "ENGAGEMENT"
        entry["durationMs"] = (event.seconds_active or 0) * 1000
        entry["scroll"] = (event.max_scroll_pct or 0) / 100
    else:
        entry["type"] = "PAGEVIEW"
        # Mismo criterio que la ingesta local: solo referrers externos y sin query string.
        entry["referrer"] = metrics_service.external_referrer(event.referrer, host)[1]
        entry["utm"] = {
            target: value
            for source, target in _UTM.items()
            if (value := getattr(event, source)) is not None
        }
    return entry


async def forward_event(event: EventIn, *, ip: str, user_agent: str) -> None:
    """Send one accepted event to the collector (no-op when not configured)."""
    settings = get_settings()
    base, key = settings.METRICS_API_URL, settings.METRICS_BEACON_KEY
    if not base or key is None or not key.get_secret_value():
        return
    site = urlparse(settings.SITE_URL)
    entry = build_entry(event, ip=ip, user_agent=user_agent, host=site.netloc)
    if entry is None:
        return
    body = {
        "key": key.get_secret_value(),
        "site": settings.METRICS_SITE_SLUG,
        "events": [entry],
    }
    # El colector valida el origen del canal; se identifica con el del blog.
    headers = {"Origin": f"{site.scheme}://{site.netloc}"}
    try:
        status, _ = await http.request("POST", f"{base.rstrip('/')}/v1/collect", body, headers)
    except httpx.HTTPError as exc:
        logger.warning("Metrics collector unavailable: %s", type(exc).__name__)
        return
    if status != 202:
        logger.warning("Metrics collector rejected the event (status %s)", status)
