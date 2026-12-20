"""Sensor platform for the Syndicat Durance Luberon (télérélevé) integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_CONTRACT_ID,
    CONF_CONTRACT_NUMBER,
    DEFAULT_BASE_URL,
    DOMAIN,
    MANUFACTURER,
    MODEL,
)
from .coordinator import (
    DuranceluberonConfigEntry,
    DuranceluberonCoordinator,
    DuranceluberonData,
)


@dataclass(frozen=True, kw_only=True)
class DuranceluberonSensorDescription(SensorEntityDescription):
    """Describes a Syndicat Durance Luberon sensor."""

    value_fn: Callable[[DuranceluberonData], float | None]
    attrs_fn: Callable[[DuranceluberonData], dict[str, Any]] | None = None


def _index_value(data: DuranceluberonData) -> float | None:
    liters = data.snapshot.index_liters
    return round(liters / 1000, 3) if liters is not None else None


def _index_attrs(data: DuranceluberonData) -> dict[str, Any]:
    snapshot = data.snapshot
    attrs: dict[str, Any] = {}
    if snapshot.index_date is not None:
        attrs["date_releve"] = snapshot.index_date.isoformat()
    if snapshot.index_serial:
        attrs["numero_serie"] = snapshot.index_serial
    return attrs


def _daily_attrs(data: DuranceluberonData) -> dict[str, Any]:
    snapshot = data.snapshot
    attrs: dict[str, Any] = {}
    if snapshot.daily_date is not None:
        attrs["date_releve"] = snapshot.daily_date.isoformat()
    attrs["estime"] = snapshot.daily_estimated
    if snapshot.daily_serial:
        attrs["numero_serie"] = snapshot.daily_serial
    return attrs


def _total_attrs(data: DuranceluberonData) -> dict[str, Any]:
    state = data.snapshot.state
    if state.base_until is None:
        return {}
    return {"jours_clotures_jusquau": state.base_until.isoformat()}


SENSORS: tuple[DuranceluberonSensorDescription, ...] = (
    DuranceluberonSensorDescription(
        key="index",
        translation_key="index",
        icon="mdi:water-meter",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=_index_value,
        attrs_fn=_index_attrs,
    ),
    DuranceluberonSensorDescription(
        key="daily_consumption",
        translation_key="daily_consumption",
        icon="mdi:water",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=1,
        value_fn=lambda data: data.snapshot.daily_consumption_l,
        attrs_fn=_daily_attrs,
    ),
    DuranceluberonSensorDescription(
        key="total_consumption",
        translation_key="total_consumption",
        icon="mdi:counter",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=0,
        value_fn=lambda data: data.snapshot.total_consumption_l,
        attrs_fn=_total_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DuranceluberonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensors from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        DuranceluberonSensor(coordinator, entry, description) for description in SENSORS
    )


class DuranceluberonSensor(CoordinatorEntity[DuranceluberonCoordinator], SensorEntity):
    """Sensor reading data from the Duranceluberon coordinator."""

    entity_description: DuranceluberonSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DuranceluberonCoordinator,
        entry: DuranceluberonConfigEntry,
        description: DuranceluberonSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        contract_label = entry.data.get(CONF_CONTRACT_NUMBER, entry.data[CONF_CONTRACT_ID])
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Télérélevé {contract_label}",
            manufacturer=MANUFACTURER,
            model=MODEL,
            configuration_url=DEFAULT_BASE_URL.removesuffix("/api"),
        )

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
