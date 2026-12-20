"""End-to-end tests of the API client against a local fake portal.

These tests use a real aiohttp ClientSession with a DummyCookieJar to make sure
the ``Authorization`` cookie is sent back to the server and the JSON:API
requests match what the real portal expects.
"""

from __future__ import annotations

from datetime import date

import aiohttp
from aiohttp import web

from custom_components.duranceluberon.api import DuranceluberonApi
from custom_components.duranceluberon.const import API_ID

SIGNIN_RESPONSE = {"data": [{"type": "POICL_User", "id": "42", "attributes": {}}]}

CONTRACTS_DOC = {
    "data": [
        {
            "type": "POICL_Contrat",
            "id": "98765",
            "attributes": {"numcontrat": "4520190010365006"},
            "relationships": {"pconso": {"data": {"type": "POICL_Pconso", "id": "555"}}},
        }
    ],
    "included": [
        {
            "type": "POICL_Pconso",
            "id": "555",
            "relationships": {"pdessadr": {"data": {"type": "POICL_Adresse", "id": "777"}}},
        },
        {
            "type": "POICL_Adresse",
            "id": "777",
            "attributes": {"numvoirie": "33", "nomvoie": "RUE DE LA PLACETTE", "ville": "84240 VITROLLES"},
        },
    ],
}

READINGS_DOC = {
    "data": [
        {
            "type": "PORLV_Teleconso2",
            "id": "1",
            "attributes": {"dateni": "2026-12-16T00:00:00.000Z", "ni": 42107.0, "l": 32.0},
        }
    ]
}


async def test_full_flow_against_fake_portal() -> None:
    seen: dict[str, str] = {}

    async def handle_signin(request: web.Request) -> web.Response:
        body = await request.json()
        assert body == {
            "data": {
                "type": "POICL_Signin",
                "id": "",
                "attributes": {"login": "user@example.com", "password": "s3cret"},
            }
        }
        assert request.headers["Accept"] == "application/vnd.api+json"
        assert request.headers["Api-Id"] == API_ID
        assert request.headers["Authorization"] == "JWT"
        assert request.headers["Cookie"] == "OGAWEB2227=OGAWEB24"
        assert request.headers["Origin"] == f"http://127.0.0.1:{port}"
        assert request.headers["Referer"] == f"http://127.0.0.1:{port}/public/connexion"
        return web.json_response(
            SIGNIN_RESPONSE,
            headers={"Authorization": "SESSION-TOKEN", "App-Id": "APP-1"},
        )

    async def handle_public(_: web.Request) -> web.Response:
        response = web.Response(text="<html>public portal</html>", content_type="text/html")
        response.set_cookie("OGAWEB2227", "OGAWEB24")
        return response

    async def handle_contracts(request: web.Request) -> web.Response:
        assert request.headers["Referer"] == f"http://127.0.0.1:{port}/accueil"
        seen["contracts_cookie"] = request.headers.get("Cookie", "")
        seen["contracts_include"] = request.query.get("include", "")
        return web.json_response(CONTRACTS_DOC)

    async def handle_teleindex(request: web.Request) -> web.Response:
        seen["teleindex_cookie"] = request.headers.get("Cookie", "")
        seen["sort"] = request.query.get("option[sort]", "")
        seen["algorithm"] = request.query.get("option[algorithm]", "")
        seen["path"] = request.path
        return web.json_response(READINGS_DOC)

    app = web.Application()
    app.router.add_get("/public", handle_public)
    app.router.add_post("/api/v1/iclients/signin", handle_signin)
    app.router.add_get("/api/v1/iclients/contrat", handle_contracts)
    app.router.add_get("/api/v1/iclients/teleindex2/{contract}/{start}/{end}", handle_teleindex)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]

    try:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
            api = DuranceluberonApi(session, f"http://127.0.0.1:{port}/api", "user@example.com", "s3cret")
            await api.async_login()
            contracts = await api.async_get_contracts()
            readings = await api.async_get_daily_readings(
                contracts[0].id, date(2026, 12, 10), date(2026, 12, 17)
            )
    finally:
        await runner.cleanup()

    assert "Authorization=SESSION-TOKEN" in seen["contracts_cookie"]
    assert "App-Id=APP-1" in seen["contracts_cookie"]
    assert "pconso.pdessadr" in seen["contracts_include"]

    assert "Authorization=SESSION-TOKEN" in seen["teleindex_cookie"]
    assert seen["path"] == "/api/v1/iclients/teleindex2/98765/20261210/20261217"
    assert seen["sort"] == "asc"
    assert seen["algorithm"] == "reverse"

    assert contracts[0].number == "4520190010365006"
    assert contracts[0].address == "33 RUE DE LA PLACETTE 84240 VITROLLES"
    assert len(readings) == 1
    assert readings[0].consumption_liters == 32.0
