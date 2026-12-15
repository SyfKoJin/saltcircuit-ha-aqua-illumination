"""Sensoren: Pumpenleistung, Durchfluss, Leistungsaufnahme, Diagnose."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory, UnitOfPower, UnitOfTime, UnitOfVolumeFlowRate)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

import time

from . import decode
from . import schedule as sch
from .coordinator import MobiusCoordinator
from .entity import AquaIlluminationEntity


@dataclass(frozen=True, kw_only=True)
class AISensorDescription(SensorEntityDescription):
    value_fn: Callable[[MobiusCoordinator], Any]
    needs_flow: bool = False
    attrs_fn: Callable[[MobiusCoordinator], dict[str, Any]] | None = None


def _schedule_now(c: MobiusCoordinator) -> str | None:
    points = (c.data or {}).get("schedule")
    if not points:
        return None
    now = dt_util.now()
    return sch.describe(sch.active_block(points, now.hour * 60 + now.minute))


def _schedule_attrs(c: MobiusCoordinator) -> dict[str, Any]:
    return {"bloecke": [sch.describe(pt) for pt in (c.data or {}).get("schedule") or []]}


def _clock_offset(c: MobiusCoordinator) -> int | None:
    epoch = (c.data or {}).get("clock_epoch")
    return None if epoch is None else round(epoch - time.time())


SENSORS: tuple[AISensorDescription, ...] = (
    AISensorDescription(key="scene", translation_key="scene", icon="mdi:fish",
                        value_fn=lambda c: decode.scene_label(c.data.get("scene_scene_id"), bool(c.data.get("scene_running")))),
    AISensorDescription(key="scene_remaining", translation_key="scene_remaining", device_class=SensorDeviceClass.DURATION,
                        native_unit_of_measurement=UnitOfTime.SECONDS, state_class=SensorStateClass.MEASUREMENT,
                        value_fn=lambda c: c.data.get("scene_remaining")),
    AISensorDescription(key="clock_offset", translation_key="clock_offset", device_class=SensorDeviceClass.DURATION,
                        native_unit_of_measurement=UnitOfTime.SECONDS, entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:clock-alert-outline", value_fn=_clock_offset),
    AISensorDescription(key="schedule", translation_key="schedule", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:calendar-clock", value_fn=_schedule_now, attrs_fn=_schedule_attrs),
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
    AISensorDescription(key="model", translation_key="model", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:fan-chevron-up", value_fn=lambda c: (c.identity or {}).get("model_name"),
                        attrs_fn=lambda c: {"modell_id": (c.identity or {}).get("model"),
                                            "seriennummer": c.serial,
                                            "bootloader": (c.identity or {}).get("bootloader")}),
    AISensorDescription(key="firmware", translation_key="firmware", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:chip", value_fn=lambda c: (c.identity or {}).get("firmware")),
    AISensorDescription(key="scanner", translation_key="scanner", entity_category=EntityCategory.DIAGNOSTIC,
                        icon="mdi:bluetooth-audio", value_fn=lambda c: c.data.get("best_scanner"),
                        attrs_fn=lambda c: {"adapter_signal": c.data.get("scanners") or {}}),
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
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator) if fn and self.coordinator.data else None

    @property
    def available(self) -> bool:
        # Firmware ist nach dem ersten Kontakt bekannt, auch wenn die Verbindung pausiert
        if self.entity_description.key in ("firmware", "model"):
            return self.coordinator.identity is not None
        # Signal und Adapter sind auch ohne Verbindung sichtbar (Pumpe sendet dann wieder Advertising)
        if self.entity_description.key in ("rssi", "scanner"):
            return self.coordinator.last_update_success
        return super().available
