"""Client for the metrics-navigation API (document metrics by site and public path)."""

import logging
from datetime import UTC, date, datetime
from urllib.parse import urlencode

import httpx

from app.core.config import get_settings
from app.modules.integrations import http
from app.modules.integrations.static_generator import document_uuid
from app.modules.metrics.schemas import ExternalMetrics

logger = logging.getLogger(__name__)


def _iso(day: date, *, end_of_day: bool) -> str:
    time = datetime.max.time().replace(microsecond=0) if end_of_day else datetime.min.time()
    return datetime.combine(day, time, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _auth_headers() -> dict[str, str] | None:
    key = get_settings().METRICS_ADMIN_KEY
    return {"X-Admin-Key": key.get_secret_value()} if key and key.get_secret_value() else None


async def fetch_post_metrics(
    post_id: int, slug: str, start: date, end: date
) -> ExternalMetrics | None:
    """Return the external metrics of a post, or None when disabled or unavailable."""
    settings = get_settings()
    base = settings.METRICS_API_URL
    if not base:
        return None
    query = urlencode(
        {
            "site": settings.METRICS_SITE_SLUG,
            "path": f"/blog/{slug}",
            "date_from": _iso(start, end_of_day=False),
            "date_to": _iso(end, end_of_day=True),
        }
    )
    url = f"{base.rstrip('/')}/api/v1/documents/{document_uuid(post_id)}/metrics?{query}"
    try:
        status, data = await http.request("GET", url, headers=_auth_headers())
    except httpx.HTTPError as exc:
        logger.warning("Metrics API unavailable: %s", type(exc).__name__)
        return None
    if status != 200 or not isinstance(data, dict):
        return None
    try:
        return ExternalMetrics.model_validate(data)
    except ValueError:
        logger.warning("Metrics API returned an unexpected payload")
        return None
