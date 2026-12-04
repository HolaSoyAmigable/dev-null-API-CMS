"""Site settings: admin update and public read."""

from httpx import AsyncClient

from tests.helpers import API


async def test_settings_update_and_public_read(
    client: AsyncClient,
    auth_headers: dict[str, str],
    revalidations: list[tuple[str, list[str]]],
) -> None:
    defaults = (await client.get(f"{API}/public/settings")).json()
    assert defaults["site_name"] == "dev/null"

    response = await client.patch(
        f"{API}/admin/settings",
        json={
            "author_name": "Oscar",
            "social_links": [{"label": "GitHub", "url": "https://github.com/example"}],
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["author_name"] == "Oscar"
    assert revalidations[-1][1] == ["*"]

    public = (await client.get(f"{API}/public/settings")).json()
    assert public["author_name"] == "Oscar"
    assert public["social_links"][0]["url"] == "https://github.com/example"

    invalid = await client.patch(
        f"{API}/admin/settings",
        json={"social_links": [{"label": "x", "url": "javascript:alert(1)"}]},
        headers=auth_headers,
    )
    assert invalid.status_code == 422


async def test_portfolio_settings_defaults_update_and_validation(
    client: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    defaults = (await client.get(f"{API}/public/settings")).json()
    portfolio = defaults["portfolio"]
    assert portfolio["photo_url"] == ""
    assert [lang["name"] for lang in portfolio["languages"]] == [
        "Java",
        "JavaScript",
        "MySQL",
        "C",
        "C++",
        "Python",
        "HTML",
    ]

    updated = await client.patch(
        f"{API}/admin/settings",
        json={
            "portfolio": {
                "headline": "Ingeniero de software",
                "description": "Desarrollo backend y sistemas web.",
                "photo_url": "/media/2026/01/avatar.jpg",
                "languages": [
                    {"name": "Python", "tag": "PY", "summary": "APIs con FastAPI."},
                    {"name": "C++", "tag": "C++", "summary": "Algoritmos."},
                ],
            }
        },
        headers=auth_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["portfolio"]["headline"] == "Ingeniero de software"
    assert updated.json()["portfolio"]["photo_url"] == "/media/2026/01/avatar.jpg"
    assert len(updated.json()["portfolio"]["languages"]) == 2

    public = (await client.get(f"{API}/public/settings")).json()
    assert public["portfolio"]["description"] == "Desarrollo backend y sistemas web."
    assert public["portfolio"]["languages"][0]["name"] == "Python"

    for bad_url in ["javascript:alert(1)", "//evil.example/a.png", "ftp://example.com/a.jpg"]:
        invalid = await client.patch(
            f"{API}/admin/settings",
            json={"portfolio": {"photo_url": bad_url}},
            headers=auth_headers,
        )
        assert invalid.status_code == 422
