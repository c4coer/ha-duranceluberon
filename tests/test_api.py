"""Tests for the portal API client (with a fake HTTP session)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date
from http.cookies import SimpleCookie
from typing import Any

import aiohttp
import pytest
from multidict import CIMultiDict

from custom_components.duranceluberon.api import (
    DuranceluberonAccountNotValidatedError,
    DuranceluberonApi,
    DuranceluberonApiError,
    DuranceluberonAuthError,
    DuranceluberonConnectionError,
    DuranceluberonMfaRequiredError,
    build_signin_payload,
    parse_contracts,
    parse_readings,
)
from custom_components.duranceluberon.const import API_ID

BASE_URL = "https://example.test/api"


class FakeResponse:
    """Minimal stand-in for aiohttp.ClientResponse."""

    def __init__(
        self,
        status: int = 200,
        *,
        json_data: Any = None,
        text: str | None = None,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._json = json_data
        self._text = text
        self.headers = CIMultiDict(headers or {})
        self.cookies = SimpleCookie()
        for name, value in (cookies or {}).items():
            self.cookies[name] = value

    async def text(self) -> str:
        if self._text is not None:
            return self._text
        return json.dumps(self._json)


class _ResponseContext:
    def __init__(self, response: FakeResponse) -> None:
        self._response = response

    async def __aenter__(self) -> FakeResponse:
        return self._response

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


class FakeSession:
    """Records requests and returns queued responses (or raises queued errors)."""

    def __init__(self, responses: Sequence[FakeResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.bootstrap_calls: list[dict[str, Any]] = []
        self.closed = False

    def request(self, method: str, url: str, **kwargs: Any) -> _ResponseContext:
        if method == "GET" and url.endswith("/public"):
            self.bootstrap_calls.append({"method": method, "url": url, **kwargs})
            return _ResponseContext(
                FakeResponse(
                    200,
                    text="<html>public portal</html>",
                    cookies={"OGAWEB2227": "OGAWEB24"},
                )
            )
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self._responses:
            raise AssertionError(f"No queued response for {method} {url}")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return _ResponseContext(response)

    async def close(self) -> None:
        self.closed = True


def make_api(session: FakeSession) -> DuranceluberonApi:
    return DuranceluberonApi(session, BASE_URL + "/", "user@example.com", "s3cret")


SIGNIN_OK = FakeResponse(
    200,
    json_data={"data": [{"type": "POICL_User", "id": "42", "attributes": {}}]},
    headers={"Authorization": "TOKEN-HEADER", "App-Id": "APP-1", "Sso-Id": "SSO-1"},
)

CONTRACTS_DOC = {
    "data": [
        {
            "type": "POICL_Contrat",
            "id": "98765",
            "attributes": {"numcontrat": "4520190010365006"},
            "relationships": {"pconso": {"data": {"type": "POICL_Pconso", "id": "555"}}},
        },
        {
            "type": "POICL_Contrat",
            "id": "111",
            "attributes": {"numcontrat": "123456"},
            "relationships": {},
        },
    ],
    "included": [
        {
            "type": "POICL_Pconso",
            "id": "555",
            "attributes": {"numpconso": "1"},
            "relationships": {
                "pdessadr": {"data": {"type": "POICL_Adresse", "id": "777"}}
            },
        },
        {
            "type": "POICL_Adresse",
            "id": "777",
            "attributes": {
                "numvoirie": "33",
                "cpltnumvoi": "",
                "nomvoie": "RUE DE LA PLACETTE",
                "ville": "84240 VITROLLES",
            },
        },
    ],
}

READINGS_DOC = {
    "data": [
        {
            "type": "PORLV_Teleconso2",
            "id": "2",
            "attributes": {"dateni": "2026-12-17T00:00:00.000Z", "add": True},
        },
        {
            "type": "PORLV_Teleconso2",
            "id": "1",
            "attributes": {
                "dateni": "2026-12-16T00:00:00.000Z",
                "ni": 42107.0,
                "l": "32.5",
                "numserie": "SN123",
                "estimated_consumption": False,
                "previous_dateni": "2026-12-15T00:00:00.000Z",
                "after_dateni": None,
            },
        },
    ]
}


async def test_login_payload_and_cookies_forwarded() -> None:
    session = FakeSession([SIGNIN_OK, FakeResponse(200, json_data=CONTRACTS_DOC)])
    api = make_api(session)

    await api.async_login()
    contracts = await api.async_get_contracts()

    signin_call, contracts_call = session.calls
    assert session.bootstrap_calls[0]["url"] == "https://example.test/public"
    assert signin_call["method"] == "POST"
    assert signin_call["url"] == f"{BASE_URL}/v1/iclients/signin"
    assert signin_call["json"] == build_signin_payload("user@example.com", "s3cret")
    assert signin_call["json"]["data"]["type"] == "POICL_Signin"
    assert signin_call["json"]["data"]["attributes"] == {
        "login": "user@example.com",
        "password": "s3cret",
    }
    assert signin_call["headers"]["Accept"] == "application/vnd.api+json"
    assert signin_call["headers"]["Content-Type"] == "application/vnd.api+json"
    # The portal's axios interceptor always sends these headers, even before login.
    assert signin_call["headers"]["Api-Id"] == API_ID
    assert signin_call["headers"]["Authorization"] == "JWT"
    assert signin_call["headers"]["Cookie"] == "OGAWEB2227=OGAWEB24"
    assert signin_call["headers"]["Origin"] == "https://example.test"
    assert signin_call["headers"]["Referer"] == "https://example.test/public/connexion"

    assert contracts_call["method"] == "GET"
    assert contracts_call["url"] == f"{BASE_URL}/v1/iclients/contrat"
    assert "pconso.pdessadr" in contracts_call["params"]["include"]
    assert contracts_call["headers"]["Api-Id"] == API_ID
    assert contracts_call["headers"]["Authorization"] == "TOKEN-HEADER"
    assert contracts_call["headers"]["App-Id"] == "APP-1"
    assert contracts_call["headers"]["Sso-Id"] == "SSO-1"
    assert contracts_call["headers"]["Referer"] == "https://example.test/accueil"
    cookies = contracts_call["headers"]["Cookie"]
    assert "Authorization=TOKEN-HEADER" in cookies
    assert "App-Id=APP-1" in cookies
    assert "Sso-Id=SSO-1" in cookies

    assert [contract.id for contract in contracts] == ["98765", "111"]
    assert contracts[0].number == "4520190010365006"
    assert contracts[0].address == "33 RUE DE LA PLACETTE 84240 VITROLLES"
    assert contracts[0].label == "Contrat n° 4520190010365006 — 33 RUE DE LA PLACETTE 84240 VITROLLES"
    assert contracts[1].label == "Contrat n° 123456"
    assert contracts[1].address is None


async def test_authorization_cookie_encoded_and_header_plain() -> None:
    """The portal token has spaces/quotes: cookie must be percent-encoded."""
    token = 'Jwt id="abc def=ghi"'
    session = FakeSession(
        [
            FakeResponse(
                201,
                json_data={"data": [{"type": "POICL_User", "id": "42", "attributes": {}}]},
                headers={"Authorization": token},
            ),
            FakeResponse(200, json_data={"data": []}),
        ]
    )
    api = make_api(session)
    await api.async_login()
    await api.async_get_contracts()

    headers = session.calls[1]["headers"]
    assert headers["Authorization"] == token
    assert "Authorization=Jwt%20id=%22abc%20def=ghi%22" in headers["Cookie"]
    assert all(" " not in item for item in headers["Cookie"].split("; "))


async def test_server_set_cookie_overwritten_with_js_cookie_encoding() -> None:
    """Real portal: Set-Cookie is percent-encoded differently from js-cookie.

    The portal JavaScript overwrites the Authorization cookie from the
    response header using js-cookie, which leaves "=" unescaped (``%3D`` in
    the server's own Set-Cookie).  The client must send the js-cookie form.
    """
    token = 'Jwt id="abc"'
    session = FakeSession(
        [
            FakeResponse(
                201,
                json_data={"data": [{"type": "POICL_User", "id": "42", "attributes": {}}]},
                headers={"Authorization": token, "App-Id": "APP-1", "Sso-Id": "SSO-1"},
                cookies={
                    "Authorization": "Jwt%20id%3D%22abc%22",
                    "App-Id": "APP-1",
                    "Sso-Id": "SSO-1",
                    "Api-Id": "API%40client",
                },
            ),
            FakeResponse(200, json_data={"data": []}),
        ]
    )
    api = make_api(session)
    await api.async_login()
    await api.async_get_contracts()

    headers = session.calls[1]["headers"]
    assert headers["Authorization"] == token
    assert "Authorization=Jwt%20id=%22abc%22" in headers["Cookie"]
    assert "%3D" not in headers["Cookie"]
    assert "App-Id=APP-1" in headers["Cookie"]
    assert "Sso-Id=SSO-1" in headers["Cookie"]
    # Cookies only set by the server are kept as-is.
    assert "Api-Id=API%40client" in headers["Cookie"]


async def test_authorization_header_decoded_from_session_cookie() -> None:
    session = FakeSession(
        [
            FakeResponse(
                201,
                json_data={"data": [{"type": "POICL_User", "id": "42", "attributes": {}}]},
                cookies={"Authorization": "Jwt%20id%3D%22abc%22"},
                headers={"App-Id": "APP-1"},
            ),
            FakeResponse(200, json_data={"data": []}),
        ]
    )
    api = make_api(session)
    await api.async_login()
    await api.async_get_contracts()

    headers = session.calls[1]["headers"]
    assert headers["Authorization"] == 'Jwt id="abc"'
    assert headers["App-Id"] == "APP-1"
    assert "Authorization=Jwt%20id%3D%22abc%22" in headers["Cookie"]
    assert "App-Id=APP-1" in headers["Cookie"]


async def test_login_uses_set_cookie_header_when_no_authorization_header() -> None:
    session = FakeSession(
        [
            FakeResponse(
                200,
                json_data={"data": {"type": "POICL_User", "id": "1", "attributes": {}}},
                cookies={"Authorization": "TOKEN-COOKIE"},
            ),
            FakeResponse(200, json_data={"data": []}),
        ]
    )
    api = make_api(session)
    await api.async_login()
    assert await api.async_get_contracts() == []
    assert "Authorization=TOKEN-COOKIE" in session.calls[1]["headers"]["Cookie"]


async def test_daily_readings_request_and_parsing() -> None:
    session = FakeSession([SIGNIN_OK, FakeResponse(200, json_data=READINGS_DOC)])
    api = make_api(session)
    await api.async_login()

    readings = await api.async_get_daily_readings(
        "98765", date(2026, 12, 10), date(2026, 12, 17)
    )

    call = session.calls[1]
    assert call["url"] == f"{BASE_URL}/v1/iclients/teleindex2/98765/20261210/20261217"
    assert call["params"] == {"option[sort]": "asc", "option[algorithm]": "reverse"}

    assert len(readings) == 2
    real, placeholder = readings
    assert real.day == date(2026, 12, 16)
    assert real.index_liters == 42107.0
    assert real.consumption_liters == 32.5
    assert real.placeholder is False
    assert real.estimated is False
    assert real.serial == "SN123"
    assert real.previous_day == date(2026, 12, 15)
    assert real.next_day is None

    assert placeholder.day == date(2026, 12, 17)
    assert placeholder.placeholder is True
    assert placeholder.index_liters is None
    assert placeholder.consumption_liters is None


async def test_invalid_credentials_raise_auth_error() -> None:
    session = FakeSession(
        [
            FakeResponse(
                412,
                json_data={
                    "errors": [
                        {
                            "status": 500,
                            "code": 10300004,
                            "title": "Incorrect username or password.",
                        }
                    ]
                },
            )
        ]
    )
    api = make_api(session)
    with pytest.raises(DuranceluberonAuthError) as excinfo:
        await api.async_login()
    assert not isinstance(excinfo.value, DuranceluberonMfaRequiredError)
    assert not isinstance(excinfo.value, DuranceluberonAccountNotValidatedError)
    assert excinfo.value.code == "10300004"
    assert excinfo.value.status == 412
    assert "Incorrect username or password." in str(excinfo.value)


async def test_account_not_validated_error_code() -> None:
    session = FakeSession(
        [
            FakeResponse(
                412,
                json_data={"errors": [{"code": 10300017, "title": "Account not validated"}]},
            )
        ]
    )
    api = make_api(session)
    with pytest.raises(DuranceluberonAccountNotValidatedError) as excinfo:
        await api.async_login()
    assert excinfo.value.code == "10300017"
    assert not isinstance(excinfo.value, DuranceluberonMfaRequiredError)


async def test_mfa_required_by_user_token_response() -> None:
    session = FakeSession(
        [
            FakeResponse(
                200,
                json_data={"data": [{"type": "POICL_UserToken", "id": "1", "attributes": {}}]},
            )
        ]
    )
    api = make_api(session)
    with pytest.raises(DuranceluberonMfaRequiredError):
        await api.async_login()


async def test_expired_session_triggers_relogin_and_retry() -> None:
    session = FakeSession(
        [
            FakeResponse(401, json_data={"errors": [{"code": 401, "title": "Unauthorized"}]}),
            SIGNIN_OK,
            FakeResponse(200, json_data=READINGS_DOC),
        ]
    )
    api = make_api(session)

    readings = await api.async_get_daily_readings(
        "98765", date(2026, 12, 16), date(2026, 12, 16)
    )

    assert len(readings) == 2
    assert [call["url"] for call in session.calls] == [
        f"{BASE_URL}/v1/iclients/teleindex2/98765/20261216/20261216",
        f"{BASE_URL}/v1/iclients/signin",
        f"{BASE_URL}/v1/iclients/teleindex2/98765/20261216/20261216",
    ]
    assert "Cookie" not in session.calls[0]["headers"]
    assert "Authorization=TOKEN-HEADER" in session.calls[2]["headers"]["Cookie"]


async def test_api_error_on_unexpected_status() -> None:
    session = FakeSession([SIGNIN_OK, FakeResponse(500, text="Internal Server Error")])
    api = make_api(session)
    await api.async_login()
    with pytest.raises(DuranceluberonApiError) as excinfo:
        await api.async_get_contracts()
    assert excinfo.value.status == 500
    assert not isinstance(excinfo.value, DuranceluberonAuthError)


async def test_non_json_success_is_an_api_error() -> None:
    session = FakeSession(
        [FakeResponse(200, json_data={"data": [{"type": "POICL_User", "id": "1"}]}), FakeResponse(200, text="<html>oops</html>")]
    )
    api = make_api(session)
    await api.async_login()
    with pytest.raises(DuranceluberonApiError):
        await api.async_get_contracts()


async def test_connection_error() -> None:
    session = FakeSession([aiohttp.ClientError("boom")])
    api = make_api(session)
    with pytest.raises(DuranceluberonConnectionError):
        await api.async_login()


async def test_close_closes_session() -> None:
    session = FakeSession([])
    api = make_api(session)
    await api.async_close()
    assert session.closed is True


def test_parse_contracts_ignores_non_contract_resources() -> None:
    doc = {
        "data": [{"type": "POICL_Personne", "id": "1", "attributes": {}}],
        "included": [],
    }
    assert parse_contracts(doc) == []
    assert parse_contracts(None) == []


def test_parse_readings_handles_booleans_and_bad_dates() -> None:
    doc = {
        "data": [
            {
                "type": "PORLV_Teleconso2",
                "id": "1",
                "attributes": {
                    "dateni": "2026-12-15",
                    "ni": "42000",
                    "l": 10,
                    "add": 0,
                    "estimated_consumption": 1,
                },
            },
            {
                "type": "PORLV_Teleconso2",
                "id": "2",
                "attributes": {"dateni": "not-a-date", "ni": 1, "l": 1},
            },
        ]
    }
    readings = parse_readings(doc)
    assert len(readings) == 1
    assert readings[0].day == date(2026, 12, 15)
    assert readings[0].index_liters == 42000.0
    assert readings[0].consumption_liters == 10.0
    assert readings[0].placeholder is False
    assert readings[0].estimated is True
