"""Constants for the Syndicat Durance Luberon (télérélevé) integration."""

from __future__ import annotations

DOMAIN = "duranceluberon"
MANUFACTURER = "Syndicat Durance Luberon"
MODEL = "Portail abonnés — Télérélevé"

# Portal API (same origin as the web app, see /assets/app-shared-*.js in the portal)
DEFAULT_BASE_URL = "https://espace-personnel.duranceluberon.fr/api"
API_ACCEPT = "application/vnd.api+json"
MFA_REQUIRED_CODE = "10300017"

# Configuration / options keys
CONF_BASE_URL = "base_url"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_CONTRACT_ID = "contract_id"
CONF_CONTRACT_NUMBER = "contract_number"
CONF_SCAN_INTERVAL_HOURS = "scan_interval_hours"
CONF_HISTORY_DAYS = "history_days"

DEFAULT_SCAN_INTERVAL_HOURS = 6
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 24

DEFAULT_HISTORY_DAYS = 365
MIN_HISTORY_DAYS = 7
MAX_HISTORY_DAYS = 1095

# Storage
STORAGE_VERSION = 1
STORAGE_KEY = "duranceluberon"

# Units
UNIT_INDEX = "m³"
UNIT_CONSUMPTION = "L"
