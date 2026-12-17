"""Button platform for momentary LinknLink iBG commands."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from aiolinknlink import PID_GAS_BOILER_RESET

from . import LinknLinkConfigEntry
from .ble_coordinator import MiniRemoteCoordinator
from .coordinator import (
    EHomeDataUpdateCoordinator,
    EHubDataUpdateCoordinator,
    EthsDataUpdateCoordinator,
    UltraDataUpdateCoordinator,
)
from .entity import IbgCoordinatorEntity

GAS_BOILER_RESET_BUTTONS = (
    ButtonEntityDescription(
        key="vb_on",
        name="Start",
        translation_key="gas_boiler_start",
        icon="mdi:play",
    ),
    ButtonEntityDescription(
        key="vb_off",
        name="Stop",
        translation_key="gas_boiler_stop",
        icon="mdi:stop",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinknLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create momentary commands for supported iBG subdevices."""
    del hass
    coordinator = entry.runtime_data
    if isinstance(
        coordinator,
        (
            EHomeDataUpdateCoordinator,
            EHubDataUpdateCoordinator,
            UltraDataUpdateCoordinator,
            EthsDataUpdateCoordinator,
            MiniRemoteCoordinator,
        ),
    ):
        return
    async_add_entities(
        IbgMomentaryButton(coordinator, device.did, description)
        for device in coordinator.data.subdevices
        if device.pid == PID_GAS_BOILER_RESET
        for description in GAS_BOILER_RESET_BUTTONS
    )


class IbgMomentaryButton(IbgCoordinatorEntity, ButtonEntity):
    """One command that writes enable (1) and does not retain a state."""

    entity_description: ButtonEntityDescription

    def __init__(self, coordinator, did: str, description: ButtonEntityDescription) -> None:
        super().__init__(coordinator, did, description.key)
        self.entity_description = description

    async def async_press(self, **kwargs: Any) -> None:
        """Send the documented enable pulse and wait for write confirmation."""
        del kwargs
        await self.coordinator.async_set_subdevice_state(self.did, {self.key: 1})
