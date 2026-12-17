"""Switch platform for LinknLink iBG controllable subdevices."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from aiolinknlink import (
    CHILLER_ENABLED_FIELD,
    CHILLER_POWER_FIELD,
    EAC1_KEY_LOCK_FIELD,
    FREQUENCY_CONVERTER_ENABLED_FIELD,
    FREQUENCY_CONVERTER_POWER_FIELD,
    LIGHT8_MASTER_POWER_FIELD,
    MODBUS_LIGHTING_POWER_FIELD,
    MODBUS_LIGHTING_STATE_FIELD,
    PID_8_CHANNEL_LIGHT_SWITCH,
    PID_BOX7_CONTROLLER,
    PID_DTU,
    PID_EAC1_PANEL,
    PID_MODBUS_FREQUENCY_CONVERTER,
    PID_MODBUS_LIGHTING,
    PID_SINGLE_CHANNEL_LIGHT_SWITCH,
    PID_SMART_BREAKER,
    PID_THREE_CHANNEL_LIGHT_SWITCH,
    PID_TWO_CHANNEL_LIGHT_SWITCH,
    PID_WATER_COOLED_CHILLER,
    SINGLE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
    SINGLE_CHANNEL_LIGHT_POWER_FIELD,
    THREE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
    THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD,
    TWO_CHANNEL_LIGHT_BACKLIGHT_FIELD,
    TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD,
)

from . import LinknLinkConfigEntry
from .ble_coordinator import MiniRemoteCoordinator
from .coordinator import (
    EHomeDataUpdateCoordinator,
    EHubDataUpdateCoordinator,
    EthsDataUpdateCoordinator,
    UltraDataUpdateCoordinator,
)
from .entity import IbgCoordinatorEntity

BOX7_SWITCHES = tuple(
    SwitchEntityDescription(
        key=f"pwr{channel}",
        name=f"Switch {channel}",
        translation_key=f"switch_{channel}",
    )
    for channel in range(1, 8)
)
DTU_SWITCHES = BOX7_SWITCHES[:2]
LIGHT8_SWITCHES = BOX7_SWITCHES + (
    SwitchEntityDescription(
        key=LIGHT8_MASTER_POWER_FIELD,
        name="All switches",
        translation_key="all_switches",
    ),
)
SINGLE_CHANNEL_LIGHT_SWITCHES = (
    SwitchEntityDescription(
        key=SINGLE_CHANNEL_LIGHT_POWER_FIELD,
        name="Switch 1",
        translation_key="switch_1",
    ),
    SwitchEntityDescription(
        key=SINGLE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
        name="Panel backlight",
        translation_key="panel_backlight",
        icon="mdi:lightbulb-outline",
    ),
)
TWO_CHANNEL_LIGHT_SWITCHES = (
    *BOX7_SWITCHES[:2],
    SwitchEntityDescription(
        key=TWO_CHANNEL_LIGHT_BACKLIGHT_FIELD,
        name="Panel backlight",
        translation_key="panel_backlight",
        icon="mdi:lightbulb-outline",
    ),
    SwitchEntityDescription(
        key=TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD,
        name="All switches",
        translation_key="all_switches",
    ),
)
THREE_CHANNEL_LIGHT_SWITCHES = (
    *BOX7_SWITCHES[:3],
    SwitchEntityDescription(
        key=THREE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
        name="Panel backlight",
        translation_key="panel_backlight",
        icon="mdi:lightbulb-outline",
    ),
    SwitchEntityDescription(
        key=THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD,
        name="All switches",
        translation_key="all_switches",
    ),
)
SMART_BREAKER_SWITCHES = (
    SwitchEntityDescription(
        key="state",
        name="Breaker",
        translation_key="breaker",
        icon="mdi:electric-switch",
    ),
)
MODBUS_LIGHTING_SWITCHES = (
    SwitchEntityDescription(
        key=MODBUS_LIGHTING_STATE_FIELD,
        name="Light",
        translation_key="modbus_lighting",
        icon="mdi:lightbulb",
    ),
)
FREQUENCY_CONVERTER_SWITCHES = (
    SwitchEntityDescription(
        key=FREQUENCY_CONVERTER_POWER_FIELD,
        name="Power",
        translation_key="frequency_converter_power",
        icon="mdi:pump",
    ),
    SwitchEntityDescription(
        key=FREQUENCY_CONVERTER_ENABLED_FIELD,
        name="Enabled",
        translation_key="frequency_converter_enabled",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:check-circle-outline",
    ),
)
WATER_COOLED_CHILLER_SWITCHES = (
    SwitchEntityDescription(
        key=CHILLER_POWER_FIELD,
        name="Power",
        translation_key="chiller_power",
        icon="mdi:snowflake",
    ),
    SwitchEntityDescription(
        key=CHILLER_ENABLED_FIELD,
        name="Enabled",
        translation_key="chiller_enabled",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:check-circle-outline",
    ),
)
EAC1_SWITCHES = (
    SwitchEntityDescription(
        key=EAC1_KEY_LOCK_FIELD,
        name="Key lock",
        translation_key="key_lock",
        icon="mdi:lock",
    ),
)
SWITCHES_BY_PID = {
    PID_BOX7_CONTROLLER: BOX7_SWITCHES,
    PID_8_CHANNEL_LIGHT_SWITCH: LIGHT8_SWITCHES,
    PID_DTU: DTU_SWITCHES,
    PID_EAC1_PANEL: EAC1_SWITCHES,
    PID_MODBUS_FREQUENCY_CONVERTER: FREQUENCY_CONVERTER_SWITCHES,
    PID_WATER_COOLED_CHILLER: WATER_COOLED_CHILLER_SWITCHES,
    PID_SINGLE_CHANNEL_LIGHT_SWITCH: SINGLE_CHANNEL_LIGHT_SWITCHES,
    PID_TWO_CHANNEL_LIGHT_SWITCH: TWO_CHANNEL_LIGHT_SWITCHES,
    PID_THREE_CHANNEL_LIGHT_SWITCH: THREE_CHANNEL_LIGHT_SWITCHES,
    PID_SMART_BREAKER: SMART_BREAKER_SWITCHES,
    PID_MODBUS_LIGHTING: MODBUS_LIGHTING_SWITCHES,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LinknLinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create reviewed power switches for supported iBG subdevices."""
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
        IbgPowerSwitch(coordinator, device.did, description)
        for device in coordinator.data.subdevices
        for description in SWITCHES_BY_PID.get(device.pid, ())
    )


class IbgPowerSwitch(IbgCoordinatorEntity, SwitchEntity):
    """One confirmed boolean control on an iBG subdevice."""

    entity_description: SwitchEntityDescription

    def __init__(self, coordinator, did: str, description: SwitchEntityDescription) -> None:
        super().__init__(coordinator, did, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the confirmed output state."""
        value = self._value()
        return value if isinstance(value, bool) else None

    def _command_key(self) -> str:
        """Return the writable field for this switch."""
        if self.key == MODBUS_LIGHTING_STATE_FIELD:
            return MODBUS_LIGHTING_POWER_FIELD
        if self.key == "state":
            return "pwr"
        return self.key

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the output on and wait for device confirmation."""
        del kwargs
        await self.coordinator.async_set_subdevice_state(self.did, {self._command_key(): True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the output off and wait for device confirmation."""
        del kwargs
        await self.coordinator.async_set_subdevice_state(self.did, {self._command_key(): False})
