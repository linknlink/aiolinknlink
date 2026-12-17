"""Select platform for configurable LinknLink iBG subdevice fields."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from aiolinknlink import PID_DTU, PID_GAS_BOILER, PID_MODBUS_FREQUENCY_CONVERTER

from . import LinknLinkConfigEntry
from .ble_coordinator import MiniRemoteCoordinator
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


GAS_BOILER_START_OPTIONS = ("start", "stop")
GAS_BOILER_START_TO_VALUE = {"start": 0, "stop": 1}
GAS_BOILER_VALUE_TO_START = {value: option for option, value in GAS_BOILER_START_TO_VALUE.items()}
FREQUENCY_CONVERTER_PUMP_TYPE_OPTIONS = ("unclassified", "chilled_water", "cooling_water")
FREQUENCY_CONVERTER_PUMP_TYPE_TO_VALUE = {"unclassified": 0, "chilled_water": 1, "cooling_water": 2}
FREQUENCY_CONVERTER_SET_STATE_OPTIONS = ("off", "manual", "automatic")
FREQUENCY_CONVERTER_SET_STATE_TO_VALUE = {"off": 0, "manual": 1, "automatic": 2}
FREQUENCY_CONVERTER_CONTROL_METHOD_OPTIONS = ("manual", "automatic")
FREQUENCY_CONVERTER_CONTROL_METHOD_TO_VALUE = {"manual": 0, "automatic": 1}
FREQUENCY_CONVERTER_SELECTS = (
    (
        SelectEntityDescription(
            key="pump_type",
            name="Pump type",
            translation_key="frequency_converter_pump_type",
            options=list(FREQUENCY_CONVERTER_PUMP_TYPE_OPTIONS),
            entity_category=EntityCategory.CONFIG,
            icon="mdi:pump",
        ),
        FREQUENCY_CONVERTER_PUMP_TYPE_TO_VALUE,
    ),
    (
        SelectEntityDescription(
            key="set_state",
            name="Operating mode",
            translation_key="frequency_converter_set_state",
            options=list(FREQUENCY_CONVERTER_SET_STATE_OPTIONS),
            icon="mdi:cog-outline",
        ),
        FREQUENCY_CONVERTER_SET_STATE_TO_VALUE,
    ),
    (
        SelectEntityDescription(
            key="controlmethod",
            name="Control method",
            translation_key="frequency_converter_control_method",
            options=list(FREQUENCY_CONVERTER_CONTROL_METHOD_OPTIONS),
            entity_category=EntityCategory.CONFIG,
            icon="mdi:tune",
        ),
        FREQUENCY_CONVERTER_CONTROL_METHOD_TO_VALUE,
    ),
)

GAS_BOILER_START_SELECT = SelectEntityDescription(
    key="startstate",
    name="Start/stop",
    translation_key="gas_boiler_start_state",
    options=list(GAS_BOILER_START_OPTIONS),
    icon="mdi:power",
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
        (
            EHomeDataUpdateCoordinator,
            EHubDataUpdateCoordinator,
            UltraDataUpdateCoordinator,
            EthsDataUpdateCoordinator,
            MiniRemoteCoordinator,
        ),
    ):
        return
    entities: list[SelectEntity] = [
        IbgDtuAnalogModeSelect(coordinator, device.did, description)
        for device in coordinator.data.subdevices
        if device.pid == PID_DTU
        for description in DTU_ANALOG_MODE_SELECTS
    ]
    entities.extend(
        IbgGasBoilerStartSelect(coordinator, device.did)
        for device in coordinator.data.subdevices
        if device.pid == PID_GAS_BOILER
    )
    entities.extend(
        IbgFrequencyConverterSelect(coordinator, device.did, description, values)
        for device in coordinator.data.subdevices
        if device.pid == PID_MODBUS_FREQUENCY_CONVERTER
        for description, values in FREQUENCY_CONVERTER_SELECTS
    )
    async_add_entities(entities)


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


class IbgGasBoilerStartSelect(IbgCoordinatorEntity, SelectEntity):
    """Gas hot-water boiler start (0) or stop (1)."""

    entity_description = GAS_BOILER_START_SELECT

    def __init__(self, coordinator, did: str) -> None:
        super().__init__(coordinator, did, GAS_BOILER_START_SELECT.key)
        self.entity_description = GAS_BOILER_START_SELECT

    @property
    def current_option(self) -> str | None:
        """Return the confirmed start or stop command."""
        value = self._value()
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return GAS_BOILER_VALUE_TO_START.get(value)

    async def async_select_option(self, option: str) -> None:
        """Set start or stop and wait for the boiler to confirm it."""
        try:
            value = GAS_BOILER_START_TO_VALUE[option]
        except KeyError as err:
            raise ValueError(f"unsupported gas boiler start state: {option}") from err
        await self.coordinator.async_set_subdevice_state(self.did, {self.key: value})


class IbgFrequencyConverterSelect(IbgCoordinatorEntity, SelectEntity):
    """One confirmed Modbus frequency-converter mode."""

    entity_description: SelectEntityDescription

    def __init__(self, coordinator, did: str, description: SelectEntityDescription, values: dict[str, int]) -> None:
        super().__init__(coordinator, did, description.key)
        self.entity_description = description
        self._values = values
        self._options = {value: option for option, value in values.items()}

    @property
    def current_option(self) -> str | None:
        """Return the confirmed mode."""
        value = self._value()
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return self._options.get(value)

    async def async_select_option(self, option: str) -> None:
        """Set the mode and wait for the converter to confirm it."""
        try:
            value = self._values[option]
        except KeyError as err:
            raise ValueError(f"unsupported frequency converter option: {option}") from err
        await self.coordinator.async_set_subdevice_state(self.did, {self.key: value})
