"""Config flow for the Syndicat Durance Luberon (télérélevé) integration."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    DuranceluberonAccountNotValidatedError,
    DuranceluberonApi,
    DuranceluberonApiError,
    DuranceluberonAuthError,
    DuranceluberonConnectionError,
    DuranceluberonMfaRequiredError,
)
from .const import (
    CONF_BASE_URL,
    CONF_CONTRACT_ID,
    CONF_CONTRACT_NUMBER,
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL_HOURS,
    DEFAULT_BASE_URL,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)
from .models import Contract

_LOGGER = logging.getLogger(__name__)

_PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class DuranceluberonConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the configuration of a Duranceluberon account."""

    VERSION = 1

    def __init__(self) -> None:
        self._user_input: dict[str, Any] = {}
        self._contracts: list[Contract] = []
        self._reauth_entry: ConfigEntry | None = None

    # -- helpers ------------------------------------------------------------

    async def _async_fetch_contracts(
        self, email: str, password: str, base_url: str
    ) -> list[Contract]:
        """Sign in with a temporary session and return the contracts of the account."""
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=30),
        ) as session:
            api = DuranceluberonApi(session, base_url, email, password)
            await api.async_login()
            return await api.async_get_contracts()

    def _error_from_exception(self, err: Exception) -> str:
        if isinstance(err, DuranceluberonMfaRequiredError):
            _LOGGER.warning(
                "Portal sign-in requires MFA (HTTP %s, code %s)",
                err.status,
                err.code,
            )
            return "mfa_required"
        if isinstance(err, DuranceluberonAccountNotValidatedError):
            _LOGGER.warning(
                "Portal account is not validated (HTTP %s, code %s)",
                err.status,
                err.code,
            )
            return "account_not_validated"
        if isinstance(err, DuranceluberonAuthError):
            _LOGGER.warning(
                "Portal denied an authentication-protected request (HTTP %s, code %s)",
                err.status,
                err.code,
            )
            return "invalid_auth"
        if isinstance(err, DuranceluberonConnectionError):
            _LOGGER.warning(
                "Could not connect to the Duranceluberon portal (%s)",
                type(err).__name__,
            )
            return "cannot_connect"
        if isinstance(err, DuranceluberonApiError):
            _LOGGER.warning(
                "Unexpected Duranceluberon portal response (HTTP %s, code %s)",
                err.status,
                err.code,
            )
            return "api_error"
        _LOGGER.exception("Unexpected error while contacting the Duranceluberon portal")
        return "unknown"

    async def _async_create_entry_for_contract(
        self, base_input: dict[str, Any], contract: Contract
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(f"{base_input[CONF_EMAIL].lower()}_{contract.id}")
        self._abort_if_unique_id_configured()
        data = {
            **base_input,
            CONF_CONTRACT_ID: contract.id,
            CONF_CONTRACT_NUMBER: contract.number,
        }
        return self.async_create_entry(title=f"Télérélevé {contract.number}", data=data)

    # -- main flow ----------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        email = ""
        if user_input is not None:
            email = str(user_input[CONF_EMAIL]).strip()
            password = str(user_input[CONF_PASSWORD])
            base_input = {
                CONF_EMAIL: email,
                CONF_PASSWORD: password,
                CONF_BASE_URL: DEFAULT_BASE_URL,
            }
            try:
                contracts = await self._async_fetch_contracts(email, password, DEFAULT_BASE_URL)
            except Exception as err:  # noqa: BLE001 (mapped to a form error)
                errors["base"] = self._error_from_exception(err)
            else:
                if not contracts:
                    errors["base"] = "no_contracts"
                elif len(contracts) == 1:
                    return await self._async_create_entry_for_contract(base_input, contracts[0])
                else:
                    self._user_input = base_input
                    self._contracts = contracts
                    return await self.async_step_contract()

        schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=email): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
                ),
                vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_contract(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            contract = next(
                (item for item in self._contracts if item.id == user_input[CONF_CONTRACT_ID]),
                None,
            )
            if contract is not None:
                return await self._async_create_entry_for_contract(self._user_input, contract)

        schema = vol.Schema(
            {
                vol.Required(CONF_CONTRACT_ID): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=item.id, label=item.label)
                            for item in self._contracts
                        ],
                        mode="dropdown",
                    )
                )
            }
        )
        return self.async_show_form(step_id="contract", data_schema=schema)

    # -- re-authentication --------------------------------------------------

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._reauth_entry
        assert entry is not None

        if user_input is not None:
            password = str(user_input[CONF_PASSWORD])
            try:
                await self._async_fetch_contracts(
                    entry.data[CONF_EMAIL],
                    password,
                    entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
                )
            except Exception as err:  # noqa: BLE001 (mapped to a form error)
                errors["base"] = self._error_from_exception(err)
            else:
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_PASSWORD: password}
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR}),
            errors=errors,
            description_placeholders={"email": entry.data[CONF_EMAIL]},
        )

    # -- options ------------------------------------------------------------

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DuranceluberonOptionsFlow()


class DuranceluberonOptionsFlow(OptionsFlow):
    """Handle the options of a configured account."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL_HOURS,
                    default=options.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_HOURS,
                        max=MAX_SCAN_INTERVAL_HOURS,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="h",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
