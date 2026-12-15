"""Sensoren: Pumpenleistung, Durchfluss, Leistungsaufnahme, Diagnose."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfPower, UnitOfVolumeFlowRate)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


@dataclass(frozen=True, kw_only=True)
class AISensorDescription(SensorEntityDescription):
    value_fn: Callable[[MobiusCoordinator], Any]
    needs_flow: bool = False


SENSORS: tuple[AISensorDescription, ...] = (
    AISensorDescription(key="motor_speed", translation_key="motor_speed", native_unit_of_measurement=PERCENTAGE,
                        state_class=SensorStateClass.MEASUREMENT, icon="mdi:fan",
                        value_fn=lambda c: c.data.get("motor_speed")),
    AISensorDescription(key="flow", translation_key="flow", device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
                        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_HOUR,
                        state_class=SensorStateClass.MEASUREMENT, needs_flow=True,
                        value_fn=lambda c: c.data.get("flow")),
    AISensorDescription(key="power", translation_key="power", device_class=SensorDeviceClass.POWER,
                        native_unit_of_measurement=UnitOfPower.WATT, state_class=SensorStateClass.MEASUREMENT,
                        # Nur bei Vectra/NYOS geprüft; die Orbit 4 meldet hier konstant 1 -> standardmäßig aus.
                        entity_registry_enabled_default=False,
                        value_fn=lambda c: c.data.get("power")),
    AISensorDescription(key="error", translation_key="error", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:alert-circle-outline", value_fn=lambda c: c.data.get("error")),
    AISensorDescription(key="override", translation_key="override", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:hand-back-right", value_fn=lambda c: c.data.get("override")),
    AISensorDescription(key="firmware", translation_key="firmware", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:chip", value_fn=lambda c: (c.identity or {}).get("firmware")),
    AISensorDescription(key="rssi", translation_key="rssi", device_class=SensorDeviceClass.SIGNAL_STRENGTH,
                        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
                        state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC,
                        value_fn=lambda c: c.data.get("rssi")),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator: MobiusCoordinator = entry.runtime_data
    trusted = bool((coordinator.identity or {}).get("flow_trusted"))
    async_add_entities(AISensor(coordinator, d) for d in SENSORS if trusted or not d.needs_flow)


class AISensor(AquaIlluminationEntity, SensorEntity):
    entity_description: AISensorDescription

    def __init__(self, coordinator: MobiusCoordinator, description: AISensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        # Firmware ist nach dem ersten Kontakt bekannt, auch wenn die Verbindung pausiert
        if self.entity_description.key == "firmware":
            return self.coordinator.identity is not None
        return super().available
