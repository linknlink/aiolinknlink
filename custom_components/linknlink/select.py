"""Select platform for configurable LinknLink iBG subdevice fields."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from aiolinknlink import PID_DTU

from . import LinknLinkConfigEntry
from .coordinator import (
    EHomeDataUpdateCoordinator,
    EHubDataUpdateCoordinator,
    EthsDataUpdateCoordinator,
    UltraDataUpdateCoordinator,
)
from .entity import IbgCoordinatorEntity

DTU_ANALOG_MODE_OPTIONS = ("current", "voltage")
DTU_ANALOG_MODE_TO_VALUE = {"current": 0, "voltage": 1}
DTU_ANALOG_VALUE_TO_MODE = {value: option for option, value in DTU_ANALOG_MODE_TO_VALUE.items()}
DTU_ANALOG_MODE_SELECTS = tuple(
    SelectEntityDescription(
        key=f"date{channel}_type",
        name=f"Analog input {channel} mode",
        translation_key=f"analog_input_{channel}_mode",
        options=list(DTU_ANALOG_MODE_OPTIONS),
        entity_category=EntityCategory.CONFIG,
        icon="mdi:swap-horizontal",
    )
    for channel in range(1, 4)
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinknLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create DTU analog-input mode selectors."""
    del hass
    coordinator = entry.runtime_data
    if isinstance(
        coordinator,
        (EHomeDataUpdateCoordinator, EHubDataUpdateCoordinator, UltraDataUpdateCoordinator, EthsDataUpdateCoordinator),
    ):
        return
    async_add_entities(
        IbgDtuAnalogModeSelect(coordinator, device.did, description)
        for device in coordinator.data.subdevices
        if device.pid == PID_DTU
        for description in DTU_ANALOG_MODE_SELECTS
    )


class IbgDtuAnalogModeSelect(IbgCoordinatorEntity, SelectEntity):
    """One DTU analog input mode: current (0) or voltage (1)."""

    entity_description: SelectEntityDescription

    def __init__(self, coordinator, did: str, description: SelectEntityDescription) -> None:
        super().__init__(coordinator, did, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        """Return the confirmed analog input mode."""
        value = self._value()
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return DTU_ANALOG_VALUE_TO_MODE.get(value)

    async def async_select_option(self, option: str) -> None:
        """Set the mode and wait for the DTU to confirm it."""
        try:
            value = DTU_ANALOG_MODE_TO_VALUE[option]
        except KeyError as err:
            raise ValueError(f"unsupported DTU analog input mode: {option}") from err
        await self.coordinator.async_set_subdevice_state(self.did, {self.key: value})
