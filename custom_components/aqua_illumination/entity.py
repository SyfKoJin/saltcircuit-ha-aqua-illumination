"""Basisentitaet und Geraeteinfo."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MobiusCoordinator


class AquaIlluminationEntity(CoordinatorEntity[MobiusCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: MobiusCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial}_{key}"
        ident = coordinator.identity or {}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.serial)},
            manufacturer="AquaIllumination",
            model=ident.get("model_name"),
            serial_number=coordinator.serial,
            sw_version=ident.get("firmware"),
            name=f"{ident.get('model_name', 'Mobius')} {coordinator.serial[-4:]}",
        )

    @property
    def available(self) -> bool:
        return super().available and not (self.coordinator.data or {}).get("paused", False)
