"""Sensors for the Incogni integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_ACCOUNT_NAME,
    CONF_EMAIL,
    DEVICE_MANUFACTURER,
    DEVICE_MODEL,
    DOMAIN,
    SENSOR_BROKERS_HIGH,
    SENSOR_BROKERS_LOW,
    SENSOR_BROKERS_MEDIUM,
    SENSOR_BROKERS_TOTAL,
    SENSOR_COMPLETED,
    SENSOR_IN_PROGRESS,
    SENSOR_SCHEDULED,
    SENSOR_TOTAL_SENT,
)
from .coordinator import IncogniDataUpdateCoordinator


@dataclass(frozen=True, kw_only=True)
class IncogniSensorEntityDescription(SensorEntityDescription):
    """Describe an Incogni sensor."""

    data_path: tuple[str, ...]  # path into coordinator data dict


SENSOR_DESCRIPTIONS: tuple[IncogniSensorEntityDescription, ...] = (
    IncogniSensorEntityDescription(
        key=SENSOR_COMPLETED,
        name="Completed Requests",
        icon="mdi:check-circle-outline",
        native_unit_of_measurement="requests",
        state_class=SensorStateClass.TOTAL_INCREASING,
        data_path=("stats", "completed"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_IN_PROGRESS,
        name="In Progress Requests",
        icon="mdi:progress-clock",
        native_unit_of_measurement="requests",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("stats", "in_progress"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_TOTAL_SENT,
        name="Total Sent Requests",
        icon="mdi:send-outline",
        native_unit_of_measurement="requests",
        state_class=SensorStateClass.TOTAL_INCREASING,
        data_path=("stats", "total_sent"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_SCHEDULED,
        name="Scheduled Requests",
        icon="mdi:calendar-clock",
        native_unit_of_measurement="requests",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("stats", "scheduled"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_BROKERS_HIGH,
        name="High Risk Brokers",
        icon="mdi:alert-circle",
        native_unit_of_measurement="brokers",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("brokers_by_severity", "high"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_BROKERS_MEDIUM,
        name="Medium Risk Brokers",
        icon="mdi:alert",
        native_unit_of_measurement="brokers",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("brokers_by_severity", "medium"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_BROKERS_LOW,
        name="Low Risk Brokers",
        icon="mdi:information-outline",
        native_unit_of_measurement="brokers",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("brokers_by_severity", "low"),
    ),
    IncogniSensorEntityDescription(
        key=SENSOR_BROKERS_TOTAL,
        name="Total Brokers",
        icon="mdi:database-outline",
        native_unit_of_measurement="brokers",
        state_class=SensorStateClass.MEASUREMENT,
        data_path=("brokers_by_severity", "total"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Incogni sensors from a config entry."""
    entry_data = hass.data[DOMAIN][entry.entry_id]
    coordinator: IncogniDataUpdateCoordinator = (
        entry_data["coordinator"] if isinstance(entry_data, dict) else entry_data
    )

    entities: list[SensorEntity] = []

    # Standard stat / severity sensors
    for description in SENSOR_DESCRIPTIONS:
        entities.append(IncogniSensor(coordinator, entry, description))

    # Broker overview sensor (one per account) with all brokers as attributes
    entities.append(IncogniBrokerOverviewSensor(coordinator, entry))

    async_add_entities(entities)


def _resolve_path(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    """Walk a path through nested dicts."""
    value = data
    for key in path:
        if isinstance(value, dict):
            value = value.get(key, 0)
        else:
            return 0
    return value


def _account_slug(entry: ConfigEntry) -> str:
    """Return a sanitised slug for unique_id / entity name generation."""
    account_name = entry.data.get(CONF_ACCOUNT_NAME) or entry.data[CONF_EMAIL]
    return account_name.replace("@", "_at_").replace(".", "_").replace(" ", "_").lower()


def _account_display_name(entry: ConfigEntry) -> str:
    """Return the display name for this account."""
    return entry.data.get(CONF_ACCOUNT_NAME) or entry.data[CONF_EMAIL]


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    """Build a shared DeviceInfo for all sensors belonging to one account."""
    return DeviceInfo(
        entry_type=DeviceEntryType.SERVICE,
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"Incogni ({_account_display_name(entry)})",
        manufacturer=DEVICE_MANUFACTURER,
        model=DEVICE_MODEL,
        configuration_url="https://incogni.com/app",
    )


class IncogniSensor(CoordinatorEntity[IncogniDataUpdateCoordinator], SensorEntity):
    """Sensor representing a single Incogni statistic."""

    entity_description: IncogniSensorEntityDescription

    def __init__(
        self,
        coordinator: IncogniDataUpdateCoordinator,
        entry: ConfigEntry,
        description: IncogniSensorEntityDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        account_name = _account_display_name(entry)
        slug = _account_slug(entry)
        self._attr_unique_id = f"{DOMAIN}_{slug}_{description.key}"
        self._attr_name = f"Incogni {account_name} {description.name}"
        self._attr_device_info = _device_info(entry)

    @property
    def native_value(self) -> int:
        """Return the current sensor value."""
        if self.coordinator.data is None:
            return 0
        return int(
            _resolve_path(self.coordinator.data, self.entity_description.data_path)
        )


class IncogniBrokerOverviewSensor(
    CoordinatorEntity[IncogniDataUpdateCoordinator], SensorEntity
):
    """Sensor providing a full broker overview as extra state attributes."""

    # Keep the live lists available to dashboards and templates. If the combined
    # payload exceeds Recorder's limit, even the statistics unit would be lost.
    _unrecorded_attributes = frozenset(
        {"brokers", "high_risk", "medium_risk", "low_risk"}
    )

    def __init__(
        self,
        coordinator: IncogniDataUpdateCoordinator,
        entry: ConfigEntry,
    ) -> None:
        """Initialise the broker overview sensor."""
        super().__init__(coordinator)
        account_name = _account_display_name(entry)
        slug = _account_slug(entry)
        self._attr_unique_id = f"{DOMAIN}_{slug}_broker_overview"
        self._attr_name = f"Incogni {account_name} Broker Overview"
        self._attr_icon = "mdi:shield-account-outline"
        self._attr_native_unit_of_measurement = "brokers"
        self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = _device_info(entry)
        # This entity carries a large diagnostic payload. Keep it opt-in to
        # avoid unnecessary recorder database growth for new installations.
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = False

    @property
    def native_value(self) -> int:
        """Return total number of brokers."""
        if self.coordinator.data is None:
            return 0
        brokers: list[dict[str, Any]] = self.coordinator.data.get("brokers", [])
        if brokers:
            return len(brokers)
        return int(
            _resolve_path(self.coordinator.data, ("brokers_by_severity", "total"))
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return all broker details as attributes."""
        if self.coordinator.data is None:
            return {}
        brokers: list[dict[str, Any]] = self.coordinator.data.get("brokers", [])
        return {
            "brokers": brokers,
            "high_risk": [b for b in brokers if b.get("severity") == "high"],
            "medium_risk": [b for b in brokers if b.get("severity") == "medium"],
            "low_risk": [b for b in brokers if b.get("severity") == "low"],
        }
