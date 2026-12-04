"""Tests for the static site generator and external metrics clients."""

import uuid
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from pydantic import SecretStr

from app.core.config import get_settings
from app.modules.integrations import http, static_generator
from app.modules.integrations.markdown_blocks import markdown_to_blocks
from tests.helpers import API, BROWSER_HEADERS, create_post, publish

PAGE_ID = "11111111-1111-4111-8111-111111111111"
Call = tuple[str, str, dict[str, Any] | None]


@pytest.fixture
def external(monkeypatch: pytest.MonkeyPatch) -> list[Call]:
    """Enable both integrations and emulate the real services (upsert by slug, no /archive)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "STATIC_GEN_URL", "http://static.test/api/v1")
    monkeypatch.setattr(settings, "METRICS_API_URL", "http://metrics.test")
    monkeypatch.setattr(settings, "REVALIDATE_BACKOFF_SECONDS", 0.0)
    calls: list[Call] = []

    async def fake(
        method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None = None
    ) -> http.Response:
        calls.append((method, url, body))
        if url.endswith("/pages") and method == "POST":
            return 201, {"page_id": PAGE_ID, "status": "COMPLETED"}
        if url.endswith("/archive"):
            return 200, {"page_id": PAGE_ID, "status": "ARCHIVED"}
        if "/documents/" in url:
            doc = url.split("/documents/")[1].split("/")[0]
            return 200, {
                "document_id": doc,
                "metric_reference_id": "ref-1",
                "views_total": 10,
                "unique_visitors": 7,
                "avg_dwell_time_sec": 30,
                "bounce_rate_bp": 100,
                "conversion_rate_bp": 5,
                "ad_impressions": 0,
                "post_lifecycle_stage": "CRECIMIENTO",
            }
        return 404, None

    monkeypatch.setattr(http, "requester", fake)
    return calls


def test_markdown_is_split_into_blocks() -> None:
    md = "# Título\n\nHola\nmundo\n\n> cita\n\n```py\nprint(1)\n```\n\n![logo](/media/a.png)\n"
    blocks = markdown_to_blocks(md, uuid.UUID(int=1))
    assert [b["block_type"] for b in blocks] == ["HEADING", "PARAGRAPH", "QUOTE", "CODE", "IMAGE"]
    assert blocks[1]["content_payload"]["text"] == "Hola mundo"
    assert blocks[3]["content_payload"] == {"language": "py", "code": "print(1)"}
    assert [b["order_index"] for b in blocks] == [0, 1, 2, 3, 4]
    assert len({b["block_id"] for b in blocks}) == 5


async def test_publish_sends_snapshot_once_and_edits_recompile(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
    external: list[Call],
) -> None:
    post = await create_post(client, auth_headers, title="Hola externo")
    await publish(client, auth_headers, post["id"])

    assert [(m, u.rsplit("/", 1)[-1]) for m, u, _ in external] == [("POST", "pages")]
    payload = external[0][2]
    assert payload is not None
    assert payload["slug"] == post["slug"]
    assert payload["async_mode"] is False
    assert payload["document_id"] == str(static_generator.document_uuid(post["id"]))
    assert payload["canvas_blocks"]

    # Sin cambios de contenido no se vuelve a enviar.
    await static_generator.sync_publish(post["id"])
    assert len(external) == 1

    # Editar un post publicado recompila la página (upsert por slug).
    edited = await client.patch(
        f"{API}/admin/posts/{post['id']}",
        json={"content_md": "# Nuevo\n\nContenido editado"},
        headers=auth_headers,
    )
    assert edited.status_code == 200
    assert len(external) == 2
    assert external[1][2] is not None
    assert external[1][2]["canvas_blocks"][0]["content_payload"]["text"] == "Nuevo"


async def test_unpublish_archives_and_republish_recompiles(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
    external: list[Call],
) -> None:
    post = await create_post(client, auth_headers)
    await publish(client, auth_headers, post["id"])

    response = await client.post(f"{API}/admin/posts/{post['id']}/unpublish", headers=auth_headers)
    assert response.status_code == 200
    assert external[-1][1].endswith(f"/pages/{PAGE_ID}/archive")

    await publish(client, auth_headers, post["id"])
    assert len([c for c in external if c[1].endswith("/pages")]) == 2


async def test_archive_404_from_older_generator_is_tolerated(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
    external: list[Call],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous = http.requester

    async def without_archive(
        method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None = None
    ) -> http.Response:
        if url.endswith("/archive"):
            external.append((method, url, body))
            return 404, None
        return await previous(method, url, body, headers)

    monkeypatch.setattr(http, "requester", without_archive)
    post = await create_post(client, auth_headers)
    await publish(client, auth_headers, post["id"])
    await client.post(f"{API}/admin/posts/{post['id']}/unpublish", headers=auth_headers)
    assert len([c for c in external if c[1].endswith("/archive")]) == 1  # sin reintentos


async def test_server_errors_are_retried_but_client_errors_are_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "REVALIDATE_BACKOFF_SECONDS", 0.0)
    seen: list[int] = []

    def responder(code: int) -> http.Requester:
        async def fake(
            method: str,
            url: str,
            body: dict[str, Any] | None,
            headers: dict[str, str] | None = None,
        ) -> http.Response:
            seen.append(code)
            return code, None

        return fake

    monkeypatch.setattr(http, "requester", responder(503))
    status, _, attempts = await static_generator._call("POST", "http://x/pages", None, (201,))
    assert (status, attempts) == (503, get_settings().REVALIDATE_MAX_ATTEMPTS)

    seen.clear()
    monkeypatch.setattr(http, "requester", responder(422))
    status, _, attempts = await static_generator._call("POST", "http://x/pages", None, (201,))
    assert (status, attempts, len(seen)) == (422, 1, 1)


async def test_static_generator_failure_does_not_block_publishing(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "STATIC_GEN_URL", "http://static.test/api/v1")
    monkeypatch.setattr(settings, "REVALIDATE_BACKOFF_SECONDS", 0.0)

    async def broken(
        method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None = None
    ) -> http.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(http, "requester", broken)
    post = await create_post(client, auth_headers)
    published = await publish(client, auth_headers, post["id"])
    assert published["status"] == "published"


async def test_integrations_are_disabled_without_urls(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden(
        method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None = None
    ) -> http.Response:
        raise AssertionError("No debería haber llamadas externas")

    monkeypatch.setattr(http, "requester", forbidden)
    post = await create_post(client, auth_headers)
    await publish(client, auth_headers, post["id"])
    response = await client.get(f"{API}/admin/metrics/posts/{post['id']}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["external"] is None


async def test_post_metrics_include_external_snapshot(
    client: AsyncClient, auth_headers: dict[str, str], external: list[Call]
) -> None:
    post = await create_post(client, auth_headers)
    response = await client.get(f"{API}/admin/metrics/posts/{post['id']}", headers=auth_headers)
    body = response.json()["external"]
    assert body["views_total"] == 10
    assert body["document_id"] == str(static_generator.document_uuid(post["id"]))


async def test_metrics_client_queries_by_site_and_path(
    client: AsyncClient, auth_headers: dict[str, str], external: list[Call]
) -> None:
    post = await create_post(client, auth_headers, title="Ruta propia")
    await client.get(f"{API}/admin/metrics/posts/{post['id']}", headers=auth_headers)
    url = external[-1][1]
    assert "site=devnull" in url
    assert f"path=%2Fblog%2F{post['slug']}" in url
    assert "date_from=" in url and "date_to=" in url


async def test_metrics_client_sends_admin_key_when_configured(
    client: AsyncClient,
    auth_headers: dict[str, str],
    external: list[Call],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "METRICS_ADMIN_KEY", SecretStr("clave-admin"))
    seen: list[Any] = []
    previous = http.requester

    async def spy(method: str, url: str, body: Any, headers: Any = None) -> http.Response:
        seen.append(headers)
        return await previous(method, url, body, headers)

    monkeypatch.setattr(http, "requester", spy)
    post = await create_post(client, auth_headers)
    await client.get(f"{API}/admin/metrics/posts/{post['id']}", headers=auth_headers)
    assert seen == [{"X-Admin-Key": "clave-admin"}]


async def test_accepted_events_are_forwarded_without_ip_or_user_agent(
    public_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "METRICS_API_URL", "http://metrics.test")
    monkeypatch.setattr(settings, "METRICS_BEACON_KEY", SecretStr("pk_live_test_key"))
    sent: list[tuple[str, dict[str, Any] | None, dict[str, str] | None]] = []

    async def fake(
        method: str, url: str, body: dict[str, Any] | None, headers: dict[str, str] | None = None
    ) -> http.Response:
        sent.append((url, body, headers))
        return 202, {"aceptados": 1}

    monkeypatch.setattr(http, "requester", fake)
    response = await public_client.post(
        f"{API}/public/events",
        json={"path": "/blog/hola", "referrer": "https://example.org/x"},
        headers=BROWSER_HEADERS,
    )
    assert response.json()["accepted"] is True

    url, body, headers = sent[0]
    assert url == "http://metrics.test/v1/collect"
    assert body is not None
    assert body["key"] == "pk_live_test_key"
    assert body["site"] == "devnull"
    event = body["events"][0]
    assert (event["type"], event["path"]) == ("PAGEVIEW", "/blog/hola")
    assert len(event["visitor"]) == 64 and "203.0.113.10" not in str(body)
    assert BROWSER_HEADERS["User-Agent"] not in str(body)
    assert headers == {"Origin": "http://localhost:3000"}

    # Un bot no se reenvía.
    sent.clear()
    await public_client.post(
        f"{API}/public/events", json={"path": "/blog/hola"}, headers={"User-Agent": "curl/8.0"}
    )
    assert sent == []


def test_engagement_events_are_translated() -> None:
    from app.modules.integrations.metrics_forward import build_entry
    from app.modules.metrics.schemas import EventIn

    event = EventIn(type="engagement", path="/blog/x", max_scroll_pct=80, seconds_active=45)
    entry = build_entry(event, ip="203.0.113.10", user_agent="UA", host="localhost:3000")
    assert entry is not None
    assert (entry["type"], entry["durationMs"], entry["scroll"]) == ("ENGAGEMENT", 45000, 0.8)
    assert build_entry(EventIn(path="/admin/x"), ip="1.1.1.1", user_agent="UA", host="h") is None


async def test_forwarding_is_disabled_with_an_empty_key(
    public_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "METRICS_API_URL", "http://metrics.test")
    monkeypatch.setattr(settings, "METRICS_BEACON_KEY", SecretStr(""))

    async def forbidden(method: str, url: str, body: Any, headers: Any = None) -> http.Response:
        raise AssertionError("No debería reenviar sin clave")

    monkeypatch.setattr(http, "requester", forbidden)
    response = await public_client.post(
        f"{API}/public/events", json={"path": "/blog/hola"}, headers=BROWSER_HEADERS
    )
    assert response.json()["accepted"] is True


def test_forwarded_referrer_drops_query_and_internal_hosts() -> None:
    from app.modules.integrations.metrics_forward import build_entry
    from app.modules.metrics.schemas import EventIn

    def entry(referrer: str) -> dict[str, Any]:
        built = build_entry(
            EventIn(path="/blog/x", referrer=referrer),
            ip="203.0.113.10",
            user_agent="UA",
            host="localhost:3000",
        )
        assert built is not None
        return built

    assert entry("https://www.google.com/search?q=secreto")["referrer"] == (
        "https://www.google.com/search"
    )
    assert entry("http://localhost:3000/blog")["referrer"] is None


async def test_shared_http_client_is_reused_and_closed() -> None:
    first = http._get_client()
    assert http._get_client() is first
    await http.close_client()
    assert first.is_closed
    assert http._get_client() is not first
    await http.close_client()
