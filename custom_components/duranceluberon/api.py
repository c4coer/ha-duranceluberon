"""Client for the Syndicat Durance Luberon subscriber portal API.

The portal (https://espace-personnel.duranceluberon.fr) is a single page
application (JVS-Mairistem "Pôle OMEGA") that talks JSON:API to its backend
under ``/api``.  This module reproduces the few calls the integration needs:

* ``POST /v1/iclients/signin`` to authenticate (sets an ``Authorization``
  cookie / header returned in the response),
* ``GET /v1/iclients/contrat`` to list the contracts of the account,
* ``GET /v1/iclients/teleindex2/{contrat}/{debut}/{fin}`` to fetch the daily
  remote meter readings (``PORLV_Teleconso2`` records).

This is an unofficial, undocumented API: it may change without notice.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import aiohttp

from .const import (
    ACCOUNT_NOT_VALIDATED_CODE,
    API_ACCEPT,
    API_ID,
    DEFAULT_AUTHORIZATION,
)
from .models import Contract, DailyReading

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
CONTRACTS_INCLUDE = "pconso,pconso.pdessadr,redevable_actif,redevable_actif.personne"
# Characters left unescaped by js-cookie v3 (the cookie helper used by the
# portal): encodeURIComponent("...") with percent escapes for #$&+/:;<=>?@[]^`
# {}| decoded again.  The portal overwrites the Authorization / App-Id / Sso-Id
# cookies from the response headers using this encoding, so the Cookie header
# must use it too (it differs from the server's own Set-Cookie encoding, e.g.
# "=" stays "=" instead of "%3D").
_JS_COOKIE_SAFE = "!#$&'()*+-./:;<=>?@[]^_`{|}~"


class DuranceluberonError(Exception):
    """Base class for all errors raised by this integration."""


class DuranceluberonConnectionError(DuranceluberonError):
    """The portal could not be reached."""


class DuranceluberonApiError(DuranceluberonError):
    """The portal returned an unexpected response."""

    def __init__(self, message: str, code: str | None = None, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class DuranceluberonAuthError(DuranceluberonApiError):
    """Authentication failed or the session has expired."""


class DuranceluberonMfaRequiredError(DuranceluberonAuthError):
    """The account requires a 6-digit verification code (MFA)."""


class DuranceluberonAccountNotValidatedError(DuranceluberonAuthError):
    """The account (e-mail address) has not been validated yet."""


# ---------------------------------------------------------------------------
# JSON:API helpers
# ---------------------------------------------------------------------------


def build_signin_payload(email: str, password: str) -> dict[str, Any]:
    """Return the JSON:API body expected by ``POST /v1/iclients/signin``."""
    return {
        "data": {
            "type": "POICL_Signin",
            "id": "",
            "attributes": {"login": email, "password": password},
        }
    }


def _parse_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "oui", "on")
    return False


def _parse_date(value: Any) -> date | None:
    """Parse the dates returned by the portal (ISO date or datetime)."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    if len(text) == 10:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _iter_resources(doc: Any) -> list[dict[str, Any]]:
    if not isinstance(doc, dict):
        return []
    data = doc.get("data")
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    return []


def _main_resource_type(doc: Any) -> str | None:
    resources = _iter_resources(doc)
    if not resources:
        return None
    rtype = resources[0].get("type")
    return str(rtype) if rtype else None


def _error_from_doc(doc: Any, status: int) -> tuple[str | None, str]:
    """Extract the first JSON:API error as ``(code, message)``."""
    if isinstance(doc, dict):
        errors = doc.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            err = errors[0]
            code = err.get("code")
            code_str = str(code) if code is not None else None
            message = err.get("detail") or err.get("title") or f"Erreur HTTP {status}"
            return code_str, str(message)
    return None, f"Erreur HTTP {status}"


def _relationship_refs(resource: dict[str, Any]) -> list[tuple[str, str]]:
    """Return ``(type, id)`` pairs referenced by the relationships of a resource."""
    refs: list[tuple[str, str]] = []
    relationships = resource.get("relationships")
    if not isinstance(relationships, dict):
        return refs
    for relation in relationships.values():
        if not isinstance(relation, dict):
            continue
        data = relation.get("data")
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("type") and item.get("id") is not None:
                refs.append((str(item["type"]), str(item["id"])))
    return refs


def _format_address(attrs: dict[str, Any]) -> str:
    street_parts = [
        str(attrs.get(key) or "").strip() for key in ("numvoirie", "cpltnumvoi", "nomvoie")
    ]
    street = " ".join(part for part in street_parts if part)
    city = str(attrs.get("ville") or "").strip()
    return " ".join(part for part in (street, city) if part)


def _find_address(
    resource: dict[str, Any] | None,
    included: dict[tuple[str, str], dict[str, Any]],
    depth: int = 0,
) -> str | None:
    """Find the postal address attached to a resource (contract -> pconso -> pdessadr)."""
    if not isinstance(resource, dict) or depth > 4:
        return None
    relationships = resource.get("relationships")
    if isinstance(relationships, dict):
        # Prefer the dedicated address relationship when present.
        for name in ("pdessadr", "pdessa", "adresse"):
            relation = relationships.get(name)
            if not isinstance(relation, dict):
                continue
            data = relation.get("data")
            items = data if isinstance(data, list) else [data]
            for item in items:
                if isinstance(item, dict) and item.get("type") and item.get("id") is not None:
                    target = included.get((str(item["type"]), str(item["id"])))
                    if target and isinstance(target.get("attributes"), dict):
                        address = _format_address(target["attributes"])
                        if address:
                            return address
        for ref in _relationship_refs(resource):
            target = included.get(ref)
            address = _find_address(target, included, depth + 1)
            if address:
                return address
    return None


def parse_contracts(doc: Any) -> list[Contract]:
    """Build the list of contracts from the JSON:API response of ``/contrat``."""
    included: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(doc, dict) and isinstance(doc.get("included"), list):
        for item in doc["included"]:
            if isinstance(item, dict) and item.get("type") and item.get("id") is not None:
                included[(str(item["type"]), str(item["id"]))] = item

    contracts: list[Contract] = []
    for item in _iter_resources(doc):
        resource_type = str(item.get("type") or "")
        if resource_type and resource_type != "POICL_Contrat":
            continue
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        contract_id = str(item.get("id") or "")
        if not contract_id:
            continue
        number = str(attrs.get("numcontrat") or contract_id).strip()
        address = _find_address(item, included)
        label = f"Contrat n° {number}"
        if address:
            label = f"{label} — {address}"
        contracts.append(Contract(id=contract_id, number=number, label=label, address=address))
    return contracts


def parse_readings(doc: Any) -> list[DailyReading]:
    """Build the list of daily readings from the JSON:API response of ``teleindex2``."""
    readings: list[DailyReading] = []
    for item in _iter_resources(doc):
        attrs = item.get("attributes")
        if not isinstance(attrs, dict):
            continue
        day = _parse_date(attrs.get("dateni"))
        if day is None:
            continue
        serial = attrs.get("numserie")
        readings.append(
            DailyReading(
                day=day,
                index_liters=_parse_float(attrs.get("ni")),
                consumption_liters=_parse_float(attrs.get("l")),
                placeholder=_parse_bool(attrs.get("add")),
                estimated=_parse_bool(attrs.get("estimated_consumption")),
                serial=str(serial) if serial not in (None, "") else None,
                previous_day=_parse_date(attrs.get("previous_dateni")),
                next_day=_parse_date(attrs.get("after_dateni")),
            )
        )
    readings.sort(key=lambda reading: reading.day)
    return readings


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------


class DuranceluberonApi:
    """Thin async client around the portal API.

    Cookies are managed manually (``Authorization``, ``App-Id``, ``Sso-Id``...)
    so the caller should provide a session with a ``DummyCookieJar`` to avoid
    mixing them with cookies from other integrations.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        email: str,
        password: str,
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._cookies: dict[str, str] = {}
        # Session values echoed by the portal in response headers (plain,
        # decoded form, sent back as request headers).
        self._session_headers: dict[str, str] = {}

    # -- session handling ---------------------------------------------------

    def _clear_session(self) -> None:
        self._cookies.clear()
        self._session_headers.clear()

    def _capture_cookies(self, response: aiohttp.ClientResponse) -> None:
        # Cookies set by the server (including Api-Id / OGAWEB... that the
        # browser would send back too).
        for name, morsel in response.cookies.items():
            self._cookies[name] = morsel.value
        # The portal returns the session token both as a ``Set-Cookie`` cookie
        # and as plain response headers (``Authorization``, ``App-Id``,
        # ``Sso-Id``).  Its JavaScript (js-cookie) reads those headers and
        # overwrites the corresponding cookies, re-encoding them with
        # js-cookie's own rules; the Authorization request header carries the
        # plain (decoded) value.  Reproduce that exactly: both forms are
        # needed and a mismatch makes the backend reject the session (401).
        for header in ("Authorization", "App-Id", "Sso-Id"):
            value = response.headers.get(header)
            if value:
                self._session_headers[header] = value
                self._cookies[header] = quote(value, safe=_JS_COOKIE_SAFE)

        for name in ("Authorization", "App-Id", "Sso-Id"):
            if name not in self._session_headers:
                cookie_value = self._cookies.get(name)
                if cookie_value:
                    self._session_headers[name] = unquote(cookie_value)

    def _cookie_header(self) -> str:
        return "; ".join(f"{name}={value}" for name, value in self._cookies.items())

    def _build_headers(self) -> dict[str, str]:
        """Build request headers exactly like the portal's axios interceptor.

        The portal sends the session values both as cookies and as headers
        (``Authorization``, ``App-Id``, ``Sso-Id``) and always includes the
        static ``Api-Id`` header.  Omitting those headers makes the backend
        reject otherwise valid credentials.
        """
        headers = {
            "Accept": API_ACCEPT,
            "Content-Type": API_ACCEPT,
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Expires": "0",
            "Api-Id": API_ID,
            "Authorization": self._session_headers.get("Authorization", DEFAULT_AUTHORIZATION),
        }
        for name in ("App-Id", "Sso-Id"):
            value = self._session_headers.get(name)
            if value:
                headers[name] = value
        if self._cookies:
            headers["Cookie"] = self._cookie_header()
        return headers

    def _portal_public_url(self) -> str:
        """Return the public landing page URL on the API's origin."""
        parts = urlsplit(self._base_url)
        path = parts.path.removesuffix("/api").rstrip("/") + "/public"
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    async def _async_prime_portal_cookies(self) -> None:
        """Load the public page first, as the browser does before sign-in.

        The portal sets an ``OGAWEB...`` cookie on this page.  Its backend may
        reject a direct API sign-in without the initial public-site cookie.
        """
        try:
            async with self._session.request(
                "GET",
                self._portal_public_url(),
                headers={"Accept": "text/html,application/xhtml+xml"},
                timeout=REQUEST_TIMEOUT,
            ) as response:
                await response.text()
                if response.status >= 400:
                    raise DuranceluberonApiError(
                        f"Le portail a refusé la page publique (HTTP {response.status})",
                        status=response.status,
                    )
                for name, morsel in response.cookies.items():
                    self._cookies[name] = morsel.value
        except DuranceluberonApiError:
            raise
        except (TimeoutError, aiohttp.ClientError) as err:
            raise DuranceluberonConnectionError(
                f"Impossible de joindre le portail : {err}"
            ) from err

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        authenticated: bool = True,
        retry: bool = True,
    ) -> Any:
        url = f"{self._base_url}/{path.lstrip('/')}"
        headers = self._build_headers()

        is_signin = path.rstrip("/").endswith("signin")
        parts = urlsplit(self._base_url)
        origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        # The portal's browser client sends a same-origin Referer on its API
        # calls.  The sign-in POST also carries Origin (as browser POSTs do).
        headers["Referer"] = f"{origin}/public/connexion" if is_signin else f"{origin}/accueil"
        if is_signin:
            headers["Origin"] = origin
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                text = await response.text()
                status = response.status
                if is_signin:
                    self._capture_cookies(response)
        except (TimeoutError, aiohttp.ClientError) as err:
            raise DuranceluberonConnectionError(
                f"Impossible de joindre le portail : {err}"
            ) from err

        try:
            doc = json.loads(text) if text else None
        except ValueError:
            doc = None

        if is_signin and status < 400:
            _LOGGER.debug(
                "Portal sign-in succeeded (HTTP %s); resource type=%s; "
                "session headers present=%s; cookie names=%s",
                status,
                _main_resource_type(doc),
                sorted(self._session_headers),
                sorted(self._cookies),
            )

        if status == 401 and authenticated and retry:
            # Session expired: sign in again and replay the request once.
            self._clear_session()
            await self.async_login()
            return await self._request(
                method,
                path,
                params=params,
                json_body=json_body,
                authenticated=authenticated,
                retry=False,
            )

        if status >= 400:
            code, message = _error_from_doc(doc, status)
            if status in (401, 403):
                cookie_names = [
                    part.partition("=")[0].strip()
                    for part in headers.get("Cookie", "").split(";")
                    if "=" in part
                ]
                _LOGGER.debug(
                    "Portal denied %s %s (HTTP %s); session headers present=%s; "
                    "cookie names sent=%s",
                    method,
                    path,
                    status,
                    sorted(name for name in ("Authorization", "App-Id", "Sso-Id") if headers.get(name)),
                    sorted(cookie_names),
                )
            _LOGGER.debug(
                "Portal %s %s returned HTTP %s (code %s): %s",
                method,
                path,
                status,
                code,
                message,
            )
            if is_signin:
                if _main_resource_type(doc) == "POICL_UserToken":
                    raise DuranceluberonMfaRequiredError(
                        "La double authentification (code à 6 chiffres) est requise sur ce compte",
                        code,
                        status,
                    )
                if code == ACCOUNT_NOT_VALIDATED_CODE:
                    raise DuranceluberonAccountNotValidatedError(
                        "Le compte n'est pas encore validé : validez votre adresse e-mail "
                        "via le lien reçu (ou demandez un nouvel e-mail de validation sur le portail)",
                        code,
                        status,
                    )
                if status >= 500 or status == 429:
                    raise DuranceluberonApiError(message, code, status)
                raise DuranceluberonAuthError(message, code, status)
            if status in (401, 403):
                raise DuranceluberonAuthError(message, code, status)
            raise DuranceluberonApiError(message, code, status)

        if doc is None:
            raise DuranceluberonApiError("Réponse invalide du portail", status=status)
        return doc

    # -- public API -----------------------------------------------------------

    async def async_close(self) -> None:
        """Close the underlying HTTP session."""
        if not self._session.closed:
            await self._session.close()

    async def async_login(self) -> None:
        """Sign in and keep the session cookies returned by the portal."""
        self._clear_session()
        await self._async_prime_portal_cookies()
        doc = await self._request(
            "POST",
            "v1/iclients/signin",
            json_body=build_signin_payload(self._email, self._password),
            authenticated=False,
        )
        if _main_resource_type(doc) == "POICL_UserToken":
            raise DuranceluberonMfaRequiredError(
                "La double authentification (code à 6 chiffres) est requise sur ce compte",
                None,
                200,
            )
        if not self._cookies:
            _LOGGER.debug("Sign-in succeeded but the portal did not return any cookie")

    async def async_get_contracts(self) -> list[Contract]:
        """Return the contracts linked to the authenticated account."""
        doc = await self._request(
            "GET",
            "v1/iclients/contrat",
            params={"include": CONTRACTS_INCLUDE, "page[size]": "100"},
        )
        return parse_contracts(doc)

    async def async_get_daily_readings(
        self, contract_id: str, start: date, end: date
    ) -> list[DailyReading]:
        """Fetch the daily remote readings for ``start``..``end`` (inclusive)."""
        path = (
            f"v1/iclients/teleindex2/{quote(str(contract_id), safe='')}"
            f"/{start:%Y%m%d}/{end:%Y%m%d}"
        )
        doc = await self._request(
            "GET",
            path,
            params={"option[sort]": "asc", "option[algorithm]": "reverse"},
        )
        return parse_readings(doc)
