"""Focused tests for the Home Assistant iBG coordinator and entities."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.climate.const import HVACMode  # noqa: E402
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass  # noqa: E402
from homeassistant.const import (  # noqa: E402
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfReactivePower,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: E402

from aiolinknlink import (  # noqa: E402
    PID_8_CHANNEL_LIGHT_SWITCH,
    PID_BOX7_CONTROLLER,
    PID_DLT645_ELECTRICITY_METER,
    PID_DTU,
    PID_EAC1_PANEL,
    PID_ELECTRIC_VALVE_CONTROLLER,
    PID_ESENSOR_2000,
    PID_ESENSOR_2000_GEN1,
    PID_ESENSOR_2000_GEN2,
    PID_GAS_BOILER,
    PID_GAS_BOILER_RESET,
    PID_MODBUS_AC,
    PID_MODBUS_AIR_QUALITY,
    PID_MODBUS_ELECTRICITY_METER,
    PID_MODBUS_FREQUENCY_CONVERTER,
    PID_MODBUS_LIGHTING,
    PID_MODBUS_MULTI_SENSOR,
    PID_MODBUS_OCCUPANCY,
    PID_MODBUS_PRESSURE,
    PID_MODBUS_VALVE,
    PID_MODBUS_WATER_METER,
    PID_SINGLE_CHANNEL_LIGHT_SWITCH,
    PID_SMART_BREAKER,
    PID_THREE_CHANNEL_LIGHT_SWITCH,
    PID_TWO_CHANNEL_LIGHT_SWITCH,
    PID_WATER_AC_PANEL,
    PID_WATER_COOLED_CHILLER,
    IbgConnectionError,
    IbgDevice,
    IbgProtocolError,
    IbgSession,
    IbgSubDevice,
    IbgSubDeviceState,
)
from custom_components.linknlink.binary_sensor import (  # noqa: E402
    BINARY_SENSORS_BY_PID,
    DLT645_ELECTRICITY_METER_BINARY_SENSORS,
    DTU_BINARY_SENSORS,
    MODBUS_ELECTRICITY_METER_BINARY_SENSORS,
    MODBUS_OCCUPANCY_BINARY_SENSORS,
    SR3_BINARY_SENSORS,
    IbgBinarySensor,
)
from custom_components.linknlink.button import GAS_BOILER_RESET_BUTTONS, IbgMomentaryButton  # noqa: E402
from custom_components.linknlink.climate import (  # noqa: E402
    IbgEac1Climate,
    IbgModbusClimate,
    IbgWaterAcPanelClimate,
)
from custom_components.linknlink.const import resolve_local_key_hex  # noqa: E402
from custom_components.linknlink.coordinator import (  # noqa: E402
    IbgCoordinatorData,
    IbgDataUpdateCoordinator,
)
from custom_components.linknlink.entity import IbgCoordinatorEntity  # noqa: E402
from custom_components.linknlink.event import (  # noqa: E402
    EVENT_TYPE_DOUBLE_PRESSED,
    EVENT_TYPE_LONG_PRESSED,
    EVENT_TYPE_PRESSED,
    IbgEsensorGen1KeyEvent,
    IbgEsensorKeyEvent,
    IbgSceneKeyEvent,
)
from custom_components.linknlink.number import (  # noqa: E402
    FREQUENCY_CONVERTER_NUMBERS,
    IbgChillerTemperatureSetpoint,
    IbgDtuVoltageOutput,
    IbgFrequencyConverterNumber,
    IbgValveOpeningSetpoint,
)
from custom_components.linknlink.select import (  # noqa: E402
    DTU_ANALOG_MODE_SELECTS,
    FREQUENCY_CONVERTER_SELECTS,
    IbgDtuAnalogModeSelect,
    IbgFrequencyConverterSelect,
    IbgGasBoilerStartSelect,
)
from custom_components.linknlink.sensor import (  # noqa: E402
    BOX7_SENSORS,
    DLT645_ELECTRICITY_METER_SENSORS,
    DTU_ANALOG_INPUTS,
    DTU_ELECTRICAL_SENSORS,
    EAC1_SENSORS,
    ELECTRIC_VALVE_SENSORS,
    ESENSOR_2000_GEN1_SENSORS,
    FREQUENCY_CONVERTER_SENSORS,
    GAS_BOILER_RESET_SENSORS,
    GAS_BOILER_SENSORS,
    MODBUS_AC_SENSORS,
    MODBUS_AIR_QUALITY_SENSORS,
    MODBUS_ELECTRICITY_METER_SENSORS,
    MODBUS_LIGHTING_SENSORS,
    MODBUS_MULTI_SENSORS,
    MODBUS_OCCUPANCY_SENSORS,
    MODBUS_PRESSURE_SENSORS,
    MODBUS_WATER_SENSORS,
    SENSORS_BY_PID,
    SMART_BREAKER_SENSORS,
    SR3_SENSORS,
    VALVE_SENSORS,
    WATER_COOLED_CHILLER_SENSORS,
    IbgDtuAnalogInputSensor,
    IbgSensor,
)
from custom_components.linknlink.switch import (  # noqa: E402
    BOX7_SWITCHES,
    DTU_SWITCHES,
    EAC1_SWITCHES,
    FREQUENCY_CONVERTER_SWITCHES,
    LIGHT8_SWITCHES,
    MODBUS_LIGHTING_SWITCHES,
    SINGLE_CHANNEL_LIGHT_SWITCHES,
    SMART_BREAKER_SWITCHES,
    SWITCHES_BY_PID,
    THREE_CHANNEL_LIGHT_SWITCHES,
    TWO_CHANNEL_LIGHT_SWITCHES,
    WATER_COOLED_CHILLER_SWITCHES,
    IbgPowerSwitch,
)

GATEWAY = IbgDevice(
    id="001122334455",
    ip="192.168.1.10",
    port=80,
    mac="00:11:22:33:44:55",
    type_id=0x2B71,
)
SUBDEVICE = IbgSubDevice(
    did="00112233445566778899aabbccddeeff",
    pid="00000000000000000000000005000100",
    name="Room sensor",
    online=True,
)


def test_local_key_resolution_persists_negotiated_pairing_key() -> None:
    negotiated = b"0123456789abcdef"

    assert resolve_local_key_hex("", negotiated) == negotiated.hex()
    assert resolve_local_key_hex("fedcba9876543210fedcba9876543210", negotiated) == ("fedcba9876543210fedcba9876543210")
    assert resolve_local_key_hex("", None) == ""


def _coordinator(client: object) -> IbgDataUpdateCoordinator:
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.client = client  # type: ignore[assignment]
    coordinator.device = GATEWAY
    coordinator.session = IbgSession(device=GATEWAY, session_key=b"0123456789abcdef")
    coordinator.local_key = None
    coordinator.push_subscription = None
    coordinator._last_keypressed = {}
    coordinator._key_event_counts = {}
    coordinator._key_event_values = {}
    coordinator._last_scene_values = {}
    coordinator._scene_event_counts = {}
    coordinator._scene_event_values = {}
    return coordinator


async def test_coordinator_reauthenticates_once_after_connection_failure() -> None:
    client = AsyncMock()
    refreshed = IbgSession(device=GATEWAY, session_key=b"fedcba9876543210")
    client.list_subdevices.side_effect = [IbgConnectionError("expired"), [SUBDEVICE]]
    client.connect.return_value = refreshed
    client.read_supported_states.return_value = {SUBDEVICE.did: None}
    coordinator = _coordinator(client)

    data = await coordinator._async_update_data()

    assert data.subdevices == (SUBDEVICE,)
    assert data.states == {SUBDEVICE.did: None}
    assert coordinator.session is refreshed
    client.connect.assert_awaited_once_with(GATEWAY, local_key=None)


async def test_coordinator_converts_repeated_connection_failure() -> None:
    client = AsyncMock()
    client.list_subdevices.side_effect = IbgConnectionError("offline")
    client.connect.side_effect = IbgConnectionError("still offline")
    coordinator = _coordinator(client)

    with pytest.raises(UpdateFailed, match="Could not update"):
        await coordinator._async_update_data()


async def test_coordinator_converts_protocol_failure_without_reauth() -> None:
    client = AsyncMock()
    client.list_subdevices.side_effect = IbgProtocolError("invalid response")
    coordinator = _coordinator(client)

    with pytest.raises(UpdateFailed, match="Invalid response"):
        await coordinator._async_update_data()
    client.connect.assert_not_awaited()


def test_entity_availability_and_safe_value() -> None:
    state = IbgSubDeviceState(
        SUBDEVICE,
        {"temperature": 25.5},
        datetime.now(UTC),
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData((SUBDEVICE,), {SUBDEVICE.did: state})
    coordinator.last_update_success = True
    entity = IbgCoordinatorEntity(coordinator, SUBDEVICE.did, "temperature")

    assert entity.available
    assert entity._value() == 25.5
    assert entity.device_info["identifiers"] == {("linknlink", f"{GATEWAY.id}_{SUBDEVICE.did}")}
    assert entity.device_info["model_id"] == SUBDEVICE.pid
    assert entity.device_info["via_device"] == ("linknlink", GATEWAY.id)

    coordinator.data = IbgCoordinatorData((SUBDEVICE,), {SUBDEVICE.did: None})
    assert not entity.available
    assert entity._value() is None


def test_coordinator_counts_only_two_to_one_key_edges() -> None:
    coordinator = _coordinator(AsyncMock())

    def key_state(value: int) -> IbgSubDeviceState:
        return IbgSubDeviceState(SUBDEVICE, {"keypressed": value}, datetime.now(UTC))

    coordinator._track_key_edges({SUBDEVICE.did: key_state(1)})
    assert coordinator._key_event_counts == {}
    coordinator._track_key_edges({SUBDEVICE.did: key_state(2)})
    coordinator._track_key_edges({SUBDEVICE.did: key_state(1)})
    coordinator._track_key_edges({SUBDEVICE.did: key_state(1)})
    coordinator._track_key_edges({SUBDEVICE.did: key_state(2)})

    assert coordinator._key_event_counts == {SUBDEVICE.did: 1}


def test_coordinator_tracks_each_esensor_2000_push_without_poll_false_events() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef6",
        pid=PID_ESENSOR_2000,
        name="RF-4102563d",
        online=True,
    )
    coordinator = _coordinator(AsyncMock())

    def key_state(value: int) -> IbgSubDeviceState:
        return IbgSubDeviceState(device, {"keypressed": value}, datetime.now(UTC))

    coordinator._track_key_edges({device.did: key_state(1)})
    assert coordinator._key_event_counts == {}
    coordinator._track_key_edges({device.did: key_state(1)})
    assert coordinator._key_event_counts == {}
    coordinator._track_key_edges({device.did: key_state(1)}, from_push=True)
    coordinator._track_key_edges({device.did: key_state(1)}, from_push=True)
    coordinator._track_key_edges({device.did: key_state(3)}, from_push=True)
    coordinator._track_key_edges({device.did: key_state(4)}, from_push=True)

    assert coordinator._key_event_counts == {device.did: 4}
    assert coordinator._key_event_values == {device.did: 4}


def test_esensor_2000_event_entity_maps_all_documented_actions() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef6",
        pid=PID_ESENSOR_2000,
        name="RF-4102563d",
        online=True,
    )
    state = IbgSubDeviceState(device, {"keypressed": 0}, datetime.now(UTC))
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData((device,), {device.did: state})
    coordinator.last_update_success = True
    entity = IbgEsensorKeyEvent(coordinator, device.did)
    entity._trigger_event = Mock()  # type: ignore[method-assign]
    entity.async_write_ha_state = Mock()  # type: ignore[method-assign]

    for count, value, expected in (
        (1, 1, EVENT_TYPE_PRESSED),
        (2, 3, EVENT_TYPE_DOUBLE_PRESSED),
        (3, 4, EVENT_TYPE_LONG_PRESSED),
    ):
        coordinator.data = IbgCoordinatorData(
            (device,),
            {device.did: state},
            {device.did: count},
            {device.did: value},
        )
        entity._handle_coordinator_update()
        entity._trigger_event.assert_called_with(expected, {"keypressed": value})


def test_coordinator_tracks_only_documented_esensor_2000_gen1_push_actions() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef7",
        pid=PID_ESENSOR_2000_GEN1,
        name="RF-548dd25a",
        online=True,
    )
    coordinator = _coordinator(AsyncMock())

    def key_state(value: int) -> IbgSubDeviceState:
        return IbgSubDeviceState(device, {"keypressed": value}, datetime.now(UTC))

    coordinator._track_key_edges({device.did: key_state(1)})
    coordinator._track_key_edges({device.did: key_state(3)})
    coordinator._track_key_edges({device.did: key_state(4)}, from_push=True)
    assert coordinator._key_event_counts == {}

    coordinator._track_key_edges({device.did: key_state(1)}, from_push=True)
    coordinator._track_key_edges({device.did: key_state(3)}, from_push=True)

    assert coordinator._key_event_counts == {device.did: 2}
    assert coordinator._key_event_values == {device.did: 3}


def test_coordinator_tracks_only_pushed_single_channel_scene_edges() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef8",
        pid=PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        name="RF-single-light",
        online=True,
    )
    coordinator = _coordinator(AsyncMock())

    def scene_state(first: int, second: int) -> IbgSubDeviceState:
        return IbgSubDeviceState(
            device,
            {"scenarioswitch_1": first, "scenarioswitch_2": second},
            datetime.now(UTC),
        )

    coordinator._track_scene_edges({device.did: scene_state(0, 0)})
    coordinator._track_scene_edges({device.did: scene_state(1, 0)})
    assert coordinator._scene_event_counts == {}
    coordinator._track_scene_edges({device.did: scene_state(0, 0)}, from_push=True)
    coordinator._track_scene_edges({device.did: scene_state(1, 1)}, from_push=True)
    coordinator._track_scene_edges({device.did: scene_state(0, 0)}, from_push=True)

    assert coordinator._scene_event_counts == {
        (device.did, "scenarioswitch_1"): 1,
        (device.did, "scenarioswitch_2"): 1,
    }


def test_coordinator_tracks_four_two_channel_scene_edges() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeefa",
        pid=PID_TWO_CHANNEL_LIGHT_SWITCH,
        name="RF-two-light",
        online=True,
    )
    coordinator = _coordinator(AsyncMock())
    values = {f"scenarioswitch_{channel}": 0 for channel in range(1, 5)}
    coordinator._track_scene_edges({device.did: IbgSubDeviceState(device, values, datetime.now(UTC))})
    values["scenarioswitch_4"] = 1
    coordinator._track_scene_edges(
        {device.did: IbgSubDeviceState(device, values, datetime.now(UTC))},
        from_push=True,
    )

    assert coordinator._scene_event_counts == {
        (device.did, "scenarioswitch_4"): 1,
    }


def test_coordinator_tracks_six_three_channel_scene_edges() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef9",
        pid=PID_THREE_CHANNEL_LIGHT_SWITCH,
        name="RF-three-light",
        online=True,
    )
    coordinator = _coordinator(AsyncMock())
    values = {f"scenarioswitch_{channel}": 0 for channel in range(1, 7)}
    coordinator._track_scene_edges({device.did: IbgSubDeviceState(device, values, datetime.now(UTC))})
    values["scenarioswitch_6"] = 1
    coordinator._track_scene_edges(
        {device.did: IbgSubDeviceState(device, values, datetime.now(UTC))},
        from_push=True,
    )

    assert coordinator._scene_event_counts == {
        (device.did, "scenarioswitch_6"): 1,
    }


def test_single_channel_scene_event_entity_emits_pressed_event() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef9",
        pid=PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        name="RF-single-light",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {device.did: IbgSubDeviceState(device, {}, datetime.now(UTC))},
        scene_event_counts={(device.did, "scenarioswitch_1"): 0},
        scene_event_values={(device.did, "scenarioswitch_1"): 1},
    )
    coordinator.last_update_success = True
    entity = IbgSceneKeyEvent(
        coordinator,
        device.did,
        "scenarioswitch_1",
        "Scene button 1",
    )
    entity._trigger_event = Mock()  # type: ignore[method-assign]
    entity.async_write_ha_state = Mock()  # type: ignore[method-assign]
    coordinator.data = IbgCoordinatorData(
        (device,),
        {device.did: IbgSubDeviceState(device, {}, datetime.now(UTC))},
        scene_event_counts={(device.did, "scenarioswitch_1"): 1},
        scene_event_values={(device.did, "scenarioswitch_1"): 1},
    )

    entity._handle_coordinator_update()

    entity._trigger_event.assert_called_once_with(
        EVENT_TYPE_PRESSED,
        {"scenarioswitch_1": 1},
    )


def test_esensor_2000_gen1_event_entity_maps_press_and_double_press() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef7",
        pid=PID_ESENSOR_2000_GEN1,
        name="RF-548dd25a",
        online=True,
    )
    state = IbgSubDeviceState(device, {"keypressed": 0}, datetime.now(UTC))
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData((device,), {device.did: state})
    coordinator.last_update_success = True
    entity = IbgEsensorGen1KeyEvent(coordinator, device.did)
    entity._trigger_event = Mock()  # type: ignore[method-assign]
    entity.async_write_ha_state = Mock()  # type: ignore[method-assign]

    for count, value, expected in (
        (1, 1, EVENT_TYPE_PRESSED),
        (2, 3, EVENT_TYPE_DOUBLE_PRESSED),
    ):
        coordinator.data = IbgCoordinatorData(
            (device,),
            {device.did: state},
            {device.did: count},
            {device.did: value},
        )
        entity._handle_coordinator_update()
        entity._trigger_event.assert_called_with(expected, {"keypressed": value})


async def test_box7_switch_uses_confirmed_coordinator_control() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef0",
        pid=PID_BOX7_CONTROLLER,
        name="BOX7",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {device.did: IbgSubDeviceState(device, {"pwr1": False}, datetime.now(UTC))},
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]
    entity = IbgPowerSwitch(coordinator, device.did, BOX7_SWITCHES[0])

    assert entity.is_on is False
    await entity.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr1": True})


async def test_8_channel_light_switch_exposes_circuits_and_master_control() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef6",
        pid=PID_8_CHANNEL_LIGHT_SWITCH,
        name="RF-light8",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {device.did: IbgSubDeviceState(device, {"pwr1": False, "mpwr": False}, datetime.now(UTC))},
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]

    circuit = IbgPowerSwitch(coordinator, device.did, LIGHT8_SWITCHES[0])
    master = IbgPowerSwitch(coordinator, device.did, LIGHT8_SWITCHES[-1])

    assert circuit.is_on is False
    assert master.is_on is False
    await master.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"mpwr": True})


async def test_single_channel_light_switch_exposes_load_and_backlight_controls() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef8",
        pid=PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        name="RF-single-light",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {"pwr1": False, "bglight": True},
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]

    load = IbgPowerSwitch(coordinator, device.did, SINGLE_CHANNEL_LIGHT_SWITCHES[0])
    backlight = IbgPowerSwitch(coordinator, device.did, SINGLE_CHANNEL_LIGHT_SWITCHES[1])

    assert load.is_on is False
    assert backlight.is_on is True
    await backlight.async_turn_off()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(
        device.did,
        {"bglight": False},
    )


async def test_two_channel_light_switch_exposes_two_loads_backlight_and_master() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeefb",
        pid=PID_TWO_CHANNEL_LIGHT_SWITCH,
        name="RF-two-light",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {"pwr1": False, "pwr2": True, "bglight": False, "mpwr": False},
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]

    channel_2 = IbgPowerSwitch(coordinator, device.did, TWO_CHANNEL_LIGHT_SWITCHES[1])
    master = IbgPowerSwitch(coordinator, device.did, TWO_CHANNEL_LIGHT_SWITCHES[3])

    assert channel_2.is_on is True
    assert master.is_on is False
    await master.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(
        device.did,
        {"mpwr": True},
    )


async def test_three_channel_light_switch_exposes_three_loads_backlight_and_master() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef9",
        pid=PID_THREE_CHANNEL_LIGHT_SWITCH,
        name="RF-three-light",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {"pwr1": True, "pwr2": False, "pwr3": True, "bglight": False, "mpwr": False},
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]

    channel_3 = IbgPowerSwitch(coordinator, device.did, THREE_CHANNEL_LIGHT_SWITCHES[2])
    master = IbgPowerSwitch(coordinator, device.did, THREE_CHANNEL_LIGHT_SWITCHES[4])

    assert channel_3.is_on is True
    assert master.is_on is False
    await master.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"mpwr": True})


async def test_dtu_entities_use_input_modes_and_confirmed_controls() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef1",
        pid=PID_DTU,
        name="DTU",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {
                    "d1": 12.34,
                    "date1_type": 0,
                    "d2": 7.5,
                    "date2_type": 1,
                    "signalinput1": True,
                    "voltage": 8.0,
                },
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]

    current_input = IbgDtuAnalogInputSensor(coordinator, device.did, DTU_ANALOG_INPUTS[0])
    voltage_input = IbgDtuAnalogInputSensor(coordinator, device.did, DTU_ANALOG_INPUTS[1])
    signal = IbgBinarySensor(coordinator, device.did, DTU_BINARY_SENSORS[0])
    output = IbgDtuVoltageOutput(coordinator, device.did)

    assert current_input.native_value == 12.34
    assert current_input.device_class == SensorDeviceClass.CURRENT
    assert current_input.native_unit_of_measurement == UnitOfElectricCurrent.MILLIAMPERE
    assert voltage_input.native_value == 7.5
    assert voltage_input.device_class == SensorDeviceClass.VOLTAGE
    assert voltage_input.native_unit_of_measurement == UnitOfElectricPotential.VOLT
    assert signal.is_on is True
    assert output.native_value == 8.0
    await output.async_set_native_value(7.5)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"voltage": 7.5})

    current_mode = IbgDtuAnalogModeSelect(coordinator, device.did, DTU_ANALOG_MODE_SELECTS[0])
    voltage_mode = IbgDtuAnalogModeSelect(coordinator, device.did, DTU_ANALOG_MODE_SELECTS[1])
    assert current_mode.current_option == "current"
    assert voltage_mode.current_option == "voltage"
    assert current_mode.options == ["current", "voltage"]
    await current_mode.async_select_option("voltage")
    coordinator.async_set_subdevice_state.assert_awaited_with(device.did, {"date1_type": 1})


async def test_modbus_ac_climate_maps_state_and_uses_confirmed_controls() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef2",
        pid=PID_MODBUS_AC,
        name="PLC-2",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {"pwr": True, "ac_mode": 0, "mark": 3, "temp": 20, "envtemp": 23.0, "errcode": 1},
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]
    entity = IbgModbusClimate(coordinator, device.did)

    assert entity.hvac_mode == HVACMode.COOL
    assert entity.fan_mode == "high"
    assert entity.target_temperature == 20.0
    assert entity.current_temperature == 23.0

    await entity.async_set_hvac_mode(HVACMode.OFF)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": False})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_hvac_mode(HVACMode.HEAT)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": True, "ac_mode": 1})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_fan_mode("medium")
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"mark": 2})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_temperature(temperature=24.0)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"temp": 24.0})


async def test_water_ac_panel_climate_maps_state_and_uses_confirmed_controls() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef3",
        pid=PID_WATER_AC_PANEL,
        name="RF-b951a3b7",
        online=True,
    )
    second_device = IbgSubDevice(
        did="00112233445566778899aabbccddeef4",
        pid=PID_WATER_AC_PANEL,
        name="RF-second-panel",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device, second_device),
        {
            device.did: IbgSubDeviceState(
                device,
                {"pwr": True, "ac_mode": 0, "ac_mark": 0, "temp": 25, "insidetemp": 29},
                datetime.now(UTC),
            ),
            second_device.did: IbgSubDeviceState(
                second_device,
                {"pwr": False, "ac_mode": 1, "ac_mark": 1, "temp": 20, "insidetemp": 22},
                datetime.now(UTC),
            ),
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]
    entity = IbgWaterAcPanelClimate(coordinator, device.did)
    second_entity = IbgWaterAcPanelClimate(coordinator, second_device.did)

    assert entity.hvac_mode == HVACMode.COOL
    assert entity.fan_mode == "auto"
    assert entity.target_temperature == 25.0
    assert entity.current_temperature == 29.0
    assert entity.min_temp == 5
    assert entity.max_temp == 35
    assert second_entity.hvac_mode == HVACMode.OFF
    assert entity.unique_id != second_entity.unique_id

    await entity.async_set_hvac_mode(HVACMode.OFF)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": False})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_hvac_mode(HVACMode.FAN_ONLY)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": True, "ac_mode": 3})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_fan_mode("high")
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"ac_mark": 3})
    coordinator.async_set_subdevice_state.reset_mock()

    await entity.async_set_temperature(temperature=24.0)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"temp": 24.0})

    with pytest.raises(ValueError, match="Unsupported HVAC mode"):
        await entity.async_set_hvac_mode(HVACMode.DRY)


async def test_eac1_entities_map_state_and_use_confirmed_controls() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef5",
        pid=PID_EAC1_PANEL,
        name="RF-60745fe3",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {
                    "pwr": True,
                    "ac_mode": 0,
                    "ac_mark": 0,
                    "temp": 16,
                    "insidetemp": 23,
                    "insidehumid": 55,
                    "keylocked": False,
                    "acpanel_devtype": "water_cooled",
                },
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    coordinator.async_set_subdevice_state = AsyncMock()  # type: ignore[method-assign]
    climate = IbgEac1Climate(coordinator, device.did)
    lock = IbgPowerSwitch(coordinator, device.did, EAC1_SWITCHES[0])
    humidity = IbgSensor(coordinator, device.did, EAC1_SENSORS[0])
    device_type = IbgSensor(coordinator, device.did, EAC1_SENSORS[1])

    assert climate.hvac_mode == HVACMode.COOL
    assert climate.fan_mode == "auto"
    assert climate.target_temperature == 16.0
    assert climate.current_temperature == 23.0
    assert climate.min_temp == 16
    assert climate.max_temp == 30
    assert lock.is_on is False
    assert humidity.native_value == 55
    assert device_type.native_value == "water_cooled"
    assert device_type.entity_description.entity_registry_enabled_default is False

    await climate.async_set_hvac_mode(HVACMode.OFF)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": False})
    coordinator.async_set_subdevice_state.reset_mock()

    await climate.async_set_hvac_mode(HVACMode.FAN_ONLY)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": True, "ac_mode": 3})
    coordinator.async_set_subdevice_state.reset_mock()

    await climate.async_set_fan_mode("high")
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"ac_mark": 3})
    coordinator.async_set_subdevice_state.reset_mock()

    await climate.async_set_temperature(temperature=26.0)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"temp": 26.0})
    coordinator.async_set_subdevice_state.reset_mock()

    await lock.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"keylocked": True})

    with pytest.raises(ValueError, match="Unsupported HVAC mode"):
        await climate.async_set_hvac_mode(HVACMode.DRY)


@pytest.mark.asyncio
async def test_gas_boiler_controls_send_documented_commands() -> None:
    reset = IbgSubDevice("00112233445500003516010000000000", PID_GAS_BOILER_RESET, "Reset boiler", True)
    boiler = IbgSubDevice("00112233445500002316010000000000", PID_GAS_BOILER, "Boiler", True)
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.data = IbgCoordinatorData((reset, boiler), {})
    coordinator.async_set_subdevice_state = AsyncMock()

    start = IbgMomentaryButton(coordinator, reset.did, GAS_BOILER_RESET_BUTTONS[0])
    await start.async_press()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(reset.did, {"vb_on": 1})

    select = IbgGasBoilerStartSelect(coordinator, boiler.did)
    coordinator.async_set_subdevice_state.reset_mock()
    await select.async_select_option("stop")
    coordinator.async_set_subdevice_state.assert_awaited_once_with(boiler.did, {"startstate": 1})
    with pytest.raises(ValueError, match="unsupported gas boiler"):
        await select.async_select_option("hold")


@pytest.mark.asyncio
async def test_frequency_converter_entities_send_documented_commands() -> None:
    device = IbgSubDevice("0011223344550000f714010000000000", PID_MODBUS_FREQUENCY_CONVERTER, "Converter", True)
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.data = IbgCoordinatorData((device,), {device.did: {"pwr": False, "freq_set": 0.0, "pump_type": 0}})
    coordinator.async_set_subdevice_state = AsyncMock()

    switch = IbgPowerSwitch(coordinator, device.did, FREQUENCY_CONVERTER_SWITCHES[0])
    await switch.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": True})

    number = IbgFrequencyConverterNumber(coordinator, device.did, FREQUENCY_CONVERTER_NUMBERS[0])
    coordinator.async_set_subdevice_state.reset_mock()
    await number.async_set_native_value(45.0)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"freq_set": 45.0})

    description, values = FREQUENCY_CONVERTER_SELECTS[0]
    select = IbgFrequencyConverterSelect(coordinator, device.did, description, values)
    coordinator.async_set_subdevice_state.reset_mock()
    await select.async_select_option("chilled_water")
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pump_type": 1})
    with pytest.raises(ValueError, match="unsupported frequency converter"):
        await select.async_select_option("hold")


@pytest.mark.asyncio
async def test_valve_opening_setpoint_sends_documented_command() -> None:
    device = IbgSubDevice("00112233445500000b16010000000000", PID_MODBUS_VALVE, "Valve", True)
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.data = IbgCoordinatorData((device,), {device.did: {"opening_degreeset": 20}})
    coordinator.async_set_subdevice_state = AsyncMock()

    number = IbgValveOpeningSetpoint(coordinator, device.did)
    await number.async_set_native_value(55)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"opening_degreeset": 55})


@pytest.mark.asyncio
async def test_water_cooled_chiller_entities_send_documented_commands() -> None:
    device = IbgSubDevice("00112233445500000815010000000000", PID_WATER_COOLED_CHILLER, "Chiller", True)
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.data = IbgCoordinatorData(
        (device,),
        {device.did: {"pwr": False, "Whetherenable": True, "temperature_set": 7.0}},
    )
    coordinator.async_set_subdevice_state = AsyncMock()

    power = IbgPowerSwitch(coordinator, device.did, WATER_COOLED_CHILLER_SWITCHES[0])
    enabled = IbgPowerSwitch(coordinator, device.did, WATER_COOLED_CHILLER_SWITCHES[1])
    await power.async_turn_on()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"pwr": True})
    coordinator.async_set_subdevice_state.reset_mock()
    await enabled.async_turn_off()
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"Whetherenable": False})

    setpoint = IbgChillerTemperatureSetpoint(coordinator, device.did)
    coordinator.async_set_subdevice_state.reset_mock()
    await setpoint.async_set_native_value(7.5)
    coordinator.async_set_subdevice_state.assert_awaited_once_with(device.did, {"temperature_set": 7.5})


def test_entity_catalogs_are_pid_specific() -> None:
    assert len(BOX7_SWITCHES) == 7
    assert len(BOX7_SENSORS) == 12
    assert len(LIGHT8_SWITCHES) == 8
    assert len(SINGLE_CHANNEL_LIGHT_SWITCHES) == 2
    assert len(TWO_CHANNEL_LIGHT_SWITCHES) == 4
    assert len(THREE_CHANNEL_LIGHT_SWITCHES) == 5
    assert len(SMART_BREAKER_SWITCHES) == 1
    assert SMART_BREAKER_SWITCHES[0].key == "state"
    assert len(SMART_BREAKER_SENSORS) == 4
    assert {description.key for description in SMART_BREAKER_SENSORS} == {
        "devicename",
        "address",
        "modbusreadresult",
        "modbuswriteresult",
    }
    assert all(description.entity_registry_enabled_default is False for description in SMART_BREAKER_SENSORS)
    assert len(DTU_SWITCHES) == 2
    assert len(EAC1_SWITCHES) == 1
    assert len(DTU_ELECTRICAL_SENSORS) == 8
    assert len(DTU_ANALOG_INPUTS) == 3
    assert len(DTU_ANALOG_MODE_SELECTS) == 3
    assert len(DTU_BINARY_SENSORS) == 3
    assert len(SR3_SENSORS) == 4
    assert len(MODBUS_AC_SENSORS) == 1
    assert len(MODBUS_MULTI_SENSORS) == 4
    assert len(MODBUS_AIR_QUALITY_SENSORS) == 10
    assert len(MODBUS_WATER_SENSORS) == 2
    assert len(MODBUS_ELECTRICITY_METER_SENSORS) == 34
    assert len(MODBUS_ELECTRICITY_METER_BINARY_SENSORS) == 3
    assert len(DLT645_ELECTRICITY_METER_SENSORS) == 22
    assert len(DLT645_ELECTRICITY_METER_BINARY_SENSORS) == 3
    assert len(EAC1_SENSORS) == 2
    assert len(ESENSOR_2000_GEN1_SENSORS) == 3
    assert SENSORS_BY_PID[PID_BOX7_CONTROLLER] == BOX7_SENSORS
    assert SENSORS_BY_PID[PID_DTU] == DTU_ELECTRICAL_SENSORS
    assert SENSORS_BY_PID[PID_MODBUS_AC] == MODBUS_AC_SENSORS
    assert SENSORS_BY_PID[PID_MODBUS_MULTI_SENSOR] == MODBUS_MULTI_SENSORS
    assert SENSORS_BY_PID[PID_MODBUS_AIR_QUALITY] == MODBUS_AIR_QUALITY_SENSORS
    assert SENSORS_BY_PID[PID_GAS_BOILER_RESET] == GAS_BOILER_RESET_SENSORS
    assert SENSORS_BY_PID[PID_GAS_BOILER] == GAS_BOILER_SENSORS
    assert SENSORS_BY_PID[PID_MODBUS_FREQUENCY_CONVERTER] == FREQUENCY_CONVERTER_SENSORS
    assert len(FREQUENCY_CONVERTER_SENSORS) == 14
    assert len(FREQUENCY_CONVERTER_SWITCHES) == 2
    assert len(FREQUENCY_CONVERTER_SELECTS) == 3
    assert len(FREQUENCY_CONVERTER_NUMBERS) == 3
    assert SENSORS_BY_PID[PID_MODBUS_VALVE] == VALVE_SENSORS


def test_modbus_occupancy_and_pressure_catalogs() -> None:
    assert BINARY_SENSORS_BY_PID[PID_MODBUS_OCCUPANCY] == MODBUS_OCCUPANCY_BINARY_SENSORS
    assert [description.key for description in MODBUS_OCCUPANCY_BINARY_SENSORS] == ["occupancy"]
    assert SENSORS_BY_PID[PID_MODBUS_OCCUPANCY] == MODBUS_OCCUPANCY_SENSORS
    assert [description.key for description in MODBUS_OCCUPANCY_SENSORS] == [
        "address",
        "devicename",
        "modbusreadresult",
        "modbuswriteresult",
    ]

    assert SENSORS_BY_PID[PID_MODBUS_PRESSURE] == MODBUS_PRESSURE_SENSORS
    pressure = MODBUS_PRESSURE_SENSORS[0]
    assert pressure.key == "pressure"
    assert pressure.device_class == SensorDeviceClass.PRESSURE
    assert pressure.native_unit_of_measurement == "kPa"

    assert SWITCHES_BY_PID[PID_MODBUS_LIGHTING] == MODBUS_LIGHTING_SWITCHES
    assert [description.key for description in MODBUS_LIGHTING_SWITCHES] == ["pwr_state"]
    assert SENSORS_BY_PID[PID_MODBUS_LIGHTING] == MODBUS_LIGHTING_SENSORS
    assert [description.key for description in MODBUS_LIGHTING_SENSORS] == [
        "address",
        "devicename",
        "modbusreadresult",
        "modbuswriteresult",
    ]

    assert SENSORS_BY_PID[PID_ELECTRIC_VALVE_CONTROLLER] == ELECTRIC_VALVE_SENSORS
    assert [description.key for description in ELECTRIC_VALVE_SENSORS] == [
        "valvepwr",
        "motostatus",
        "dataformat",
        "lock",
        "opening_degree",
        "v2",
        "v1",
        "time1",
        "voltage",
        "calibrationstatus",
        "opening_degree1set",
        "opening_degree2set",
        "address",
        "devicename",
        "modbusreadresult",
        "modbuswriteresult",
    ]
    assert ELECTRIC_VALVE_SENSORS[8].device_class == SensorDeviceClass.VOLTAGE
    assert ELECTRIC_VALVE_SENSORS[7].native_unit_of_measurement == "ms"
    assert SENSORS_BY_PID[PID_WATER_COOLED_CHILLER] == WATER_COOLED_CHILLER_SENSORS
    assert SWITCHES_BY_PID[PID_WATER_COOLED_CHILLER] == WATER_COOLED_CHILLER_SWITCHES
    chiller_keys = [description.key for description in WATER_COOLED_CHILLER_SENSORS]
    assert chiller_keys[:6] == [
        "run_status1",
        "run_status2",
        "run_status3",
        "run_status4",
        "runningstate",
        "remotestate",
    ]
    assert chiller_keys[-5:] == ["rated_power", "address", "devicename", "modbusreadresult", "modbuswriteresult"]
    assert len(chiller_keys) == 52
    assert [description.key for description in WATER_COOLED_CHILLER_SWITCHES] == ["pwr", "Whetherenable"]
    chiller_by_key = {description.key: description for description in WATER_COOLED_CHILLER_SENSORS}
    assert chiller_by_key["power"].device_class == SensorDeviceClass.POWER
    assert chiller_by_key["outtemp1"].native_unit_of_measurement == "°C"
    assert chiller_by_key["pinsp"].native_unit_of_measurement == "kPa"
    assert chiller_by_key["set_watertemp"].entity_category is not None
    assert "temperature_set" not in chiller_keys
    assert len(VALVE_SENSORS) == 5
    assert [description.key for description in VALVE_SENSORS] == [
        "opening_degree",
        "address",
        "devicename",
        "modbusreadresult",
        "modbuswriteresult",
    ]
    assert SWITCHES_BY_PID[PID_MODBUS_FREQUENCY_CONVERTER] == FREQUENCY_CONVERTER_SWITCHES
    assert len(GAS_BOILER_RESET_BUTTONS) == 2
    assert [description.key for description in GAS_BOILER_RESET_BUTTONS] == ["vb_on", "vb_off"]
    assert IbgGasBoilerStartSelect.entity_description.key == "startstate"
    assert SENSORS_BY_PID[PID_MODBUS_WATER_METER] == MODBUS_WATER_SENSORS
    assert SENSORS_BY_PID[PID_MODBUS_ELECTRICITY_METER] == MODBUS_ELECTRICITY_METER_SENSORS
    assert SENSORS_BY_PID[PID_SMART_BREAKER] == SMART_BREAKER_SENSORS
    assert SENSORS_BY_PID[PID_DLT645_ELECTRICITY_METER] == DLT645_ELECTRICITY_METER_SENSORS
    assert SENSORS_BY_PID[PID_EAC1_PANEL] == EAC1_SENSORS
    assert PID_ESENSOR_2000 == PID_ESENSOR_2000_GEN2
    assert SENSORS_BY_PID[PID_ESENSOR_2000_GEN1] == ESENSOR_2000_GEN1_SENSORS
    assert SENSORS_BY_PID[PID_ESENSOR_2000_GEN2] == SR3_SENSORS
    assert BINARY_SENSORS_BY_PID[PID_ESENSOR_2000_GEN1] == SR3_BINARY_SENSORS
    assert BINARY_SENSORS_BY_PID[PID_ESENSOR_2000_GEN2] == SR3_BINARY_SENSORS
    assert BINARY_SENSORS_BY_PID[PID_DLT645_ELECTRICITY_METER] == DLT645_ELECTRICITY_METER_BINARY_SENSORS
    assert SWITCHES_BY_PID[PID_8_CHANNEL_LIGHT_SWITCH] == LIGHT8_SWITCHES
    assert SWITCHES_BY_PID[PID_SINGLE_CHANNEL_LIGHT_SWITCH] == SINGLE_CHANNEL_LIGHT_SWITCHES
    assert SWITCHES_BY_PID[PID_TWO_CHANNEL_LIGHT_SWITCH] == TWO_CHANNEL_LIGHT_SWITCHES
    assert SWITCHES_BY_PID[PID_THREE_CHANNEL_LIGHT_SWITCH] == THREE_CHANNEL_LIGHT_SWITCHES
    assert SWITCHES_BY_PID[PID_SMART_BREAKER] == SMART_BREAKER_SWITCHES
    assert MODBUS_WATER_SENSORS[0].device_class == SensorDeviceClass.WATER
    assert MODBUS_WATER_SENSORS[0].native_unit_of_measurement == UnitOfVolume.CUBIC_METERS
    assert MODBUS_WATER_SENSORS[0].state_class == SensorStateClass.TOTAL_INCREASING
    assert MODBUS_WATER_SENSORS[1].device_class == SensorDeviceClass.VOLUME_FLOW_RATE
    assert MODBUS_WATER_SENSORS[1].native_unit_of_measurement == UnitOfVolumeFlowRate.LITERS_PER_HOUR
    assert MODBUS_WATER_SENSORS[1].state_class == SensorStateClass.MEASUREMENT
    assert [description.name for description in BOX7_SWITCHES] == [f"Switch {channel}" for channel in range(1, 8)]
    assert len({description.name for description in BOX7_SENSORS}) == 12

    electricity_by_key = {description.key: description for description in MODBUS_ELECTRICITY_METER_SENSORS}
    assert electricity_by_key["Combenergy"].native_unit_of_measurement == UnitOfEnergy.KILO_WATT_HOUR
    assert electricity_by_key["Combenergy"].state_class == SensorStateClass.TOTAL_INCREASING
    assert electricity_by_key["Total_reactivepower"].native_unit_of_measurement == (
        UnitOfReactivePower.VOLT_AMPERE_REACTIVE
    )
    assert electricity_by_key["modbusreadresult"].device_class == SensorDeviceClass.ENUM
    assert electricity_by_key["modbusreadresult"].entity_registry_enabled_default is False
    dlt645_by_key = {description.key: description for description in DLT645_ELECTRICITY_METER_SENSORS}
    assert set(dlt645_by_key) == {
        "Combenergy",
        "totalconsum",
        "Reverenergy",
        "Aphasevolt",
        "Bphasevolt",
        "Cphasevolt",
        "Aphasecurrent",
        "Bphasecurrent",
        "Cphasecurrent",
        "power",
        "Aphasepower",
        "Bphasepower",
        "Cphasepower",
        "Combpowerfactor",
        "Apowerfactor",
        "Bpowerfactor",
        "Cpowerfactor",
        "Aphasehmccurrent",
        "Bphasehmccurrent",
        "Cphasehmccurrent",
        "elec_param",
        "address",
    }
    assert dlt645_by_key["address"].translation_key == "dlt645_address"
    assert dlt645_by_key["address"].entity_registry_enabled_default is False


def test_modbus_electricity_meter_entity_uses_stable_inventory_and_reported_name() -> None:
    device = IbgSubDevice(
        did="00112233445566778899aabbccddeef5",
        pid=PID_MODBUS_ELECTRICITY_METER,
        name="PLC-20",
        online=True,
    )
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.data = IbgCoordinatorData(
        (device,),
        {
            device.did: IbgSubDeviceState(
                device,
                {"power": 220.5, "devicename": "第一路三相电表"},
                datetime.now(UTC),
            )
        },
    )
    coordinator.last_update_success = True
    power_description = next(
        description for description in MODBUS_ELECTRICITY_METER_SENSORS if description.key == "power"
    )
    entity = IbgSensor(coordinator, device.did, power_description)

    assert entity.native_value == 220.5
    assert entity.device_info["name"] == "PLC-20 第一路三相电表"
    assert entity.unique_id == f"{GATEWAY.id}_{device.did}_power"


def test_entity_translations_cover_parameter_derived_names() -> None:
    """Keep per-channel and per-phase names available to HA's entity registry."""
    component_dir = Path(__file__).parents[1] / "custom_components" / "linknlink"
    catalogs = (
        json.loads((component_dir / "translations" / "en.json").read_text()),
        json.loads((component_dir / "translations" / "zh-Hans.json").read_text()),
    )

    for catalog in catalogs:
        sensor_names = catalog["entity"]["sensor"]
        binary_sensor_names = catalog["entity"]["binary_sensor"]
        number_names = catalog["entity"]["number"]
        select_names = catalog["entity"]["select"]
        button_names = catalog["entity"]["button"]
        switch_names = catalog["entity"]["switch"]
        climate_names = catalog["entity"]["climate"]
        event_names = catalog["entity"]["event"]
        assert all(description.translation_key in sensor_names for description in BOX7_SENSORS)
        assert all(description.translation_key in sensor_names for description in DTU_ANALOG_INPUTS)
        assert all(description.translation_key in sensor_names for description in MODBUS_MULTI_SENSORS)
        assert all(description.translation_key in sensor_names for description in MODBUS_AIR_QUALITY_SENSORS)
        assert all(description.translation_key in sensor_names for description in GAS_BOILER_SENSORS)
        assert all(description.translation_key in button_names for description in GAS_BOILER_RESET_BUTTONS)
        assert "gas_boiler_start_state" in select_names
        assert set(select_names["gas_boiler_start_state"]["state"]) == {"start", "stop"}
        assert all(description.translation_key in sensor_names for description in FREQUENCY_CONVERTER_SENSORS)
        assert all(description.translation_key in switch_names for description in FREQUENCY_CONVERTER_SWITCHES)
        assert all(description.translation_key in number_names for description in FREQUENCY_CONVERTER_NUMBERS)
        assert all(description.translation_key in sensor_names for description in VALVE_SENSORS)
        assert all(description.translation_key in sensor_names for description in MODBUS_OCCUPANCY_SENSORS)
        assert all(
            description.translation_key in binary_sensor_names for description in MODBUS_OCCUPANCY_BINARY_SENSORS
        )
        assert all(description.translation_key in sensor_names for description in MODBUS_PRESSURE_SENSORS)
        assert all(description.translation_key in sensor_names for description in WATER_COOLED_CHILLER_SENSORS)
        assert all(description.translation_key in switch_names for description in WATER_COOLED_CHILLER_SWITCHES)
        assert "chiller_temperature_setpoint" in number_names
        assert set(sensor_names["chiller_remote_state"]["state"]) == {"local", "remote"}
        assert set(sensor_names["chiller_suction_pressure_state"]["state"]) == {"normal", "high", "low"}
        assert set(sensor_names["chiller_maintenance"]["state"]) == {"normal", "maintenance"}
        assert all(description.translation_key in switch_names for description in MODBUS_LIGHTING_SWITCHES)
        assert all(description.translation_key in sensor_names for description in MODBUS_LIGHTING_SENSORS)
        assert "valve_opening_setpoint" in number_names
        assert all(description.translation_key in select_names for description, _values in FREQUENCY_CONVERTER_SELECTS)
        assert set(select_names["frequency_converter_pump_type"]["state"]) == {
            "unclassified",
            "chilled_water",
            "cooling_water",
        }
        assert set(sensor_names["pump_state"]["state"]) == {"normal", "accelerating", "decelerating"}
        assert set(sensor_names["rotation_status"]["state"]) == {"stopped", "rotating"}
        assert set(sensor_names["running_state"]["state"]) == {"stopped", "running"}
        assert all(description.translation_key in sensor_names for description in MODBUS_WATER_SENSORS)
        assert all(description.translation_key in sensor_names for description in MODBUS_ELECTRICITY_METER_SENSORS)
        assert all(description.translation_key in sensor_names for description in DLT645_ELECTRICITY_METER_SENSORS)
        assert all(description.translation_key in sensor_names for description in EAC1_SENSORS)
        assert all(description.translation_key in binary_sensor_names for description in DTU_BINARY_SENSORS)
        assert all(
            description.translation_key in binary_sensor_names
            for description in MODBUS_ELECTRICITY_METER_BINARY_SENSORS
        )
        assert all(
            description.translation_key in binary_sensor_names
            for description in DLT645_ELECTRICITY_METER_BINARY_SENSORS
        )
        assert all(description.translation_key in switch_names for description in BOX7_SWITCHES)
        assert all(description.translation_key in switch_names for description in LIGHT8_SWITCHES)
        assert all(description.translation_key in switch_names for description in SINGLE_CHANNEL_LIGHT_SWITCHES)
        assert all(description.translation_key in switch_names for description in TWO_CHANNEL_LIGHT_SWITCHES)
        assert all(description.translation_key in switch_names for description in THREE_CHANNEL_LIGHT_SWITCHES)
        assert all(description.translation_key in switch_names for description in SMART_BREAKER_SWITCHES)
        assert all(description.translation_key in switch_names for description in EAC1_SWITCHES)
        assert "voltage_output" in number_names
        assert all(description.translation_key in select_names for description in DTU_ANALOG_MODE_SELECTS)
        for description in DTU_ANALOG_MODE_SELECTS:
            assert set(select_names[description.translation_key]["state"]) == {"current", "voltage"}
        assert "fault_code" in sensor_names
        assert "air_conditioner" in climate_names
        assert "water_ac_panel" in climate_names
        assert "eac1_air_conditioner" in climate_names
        assert "esensor_key" in event_names
        assert set(event_names["esensor_key"]["event_type"]) == {
            EVENT_TYPE_PRESSED,
            EVENT_TYPE_DOUBLE_PRESSED,
            EVENT_TYPE_LONG_PRESSED,
        }
        assert set(event_names["esensor_gen1_key"]["event_type"]) == {
            EVENT_TYPE_PRESSED,
            EVENT_TYPE_DOUBLE_PRESSED,
        }
        assert set(event_names["scene_key_1"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert set(event_names["scene_key_2"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert set(event_names["scene_key_3"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert set(event_names["scene_key_4"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert set(event_names["scene_key_5"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert set(event_names["scene_key_6"]["event_type"]) == {EVENT_TYPE_PRESSED}
        assert len({switch_names[f"switch_{channel}"]["name"] for channel in range(1, 8)}) == 7


def test_esensor_2000_generations_have_distinct_device_models() -> None:
    coordinator = object.__new__(IbgDataUpdateCoordinator)
    coordinator.device = GATEWAY
    coordinator.last_update_success = True

    for pid, expected_model in (
        (PID_ESENSOR_2000_GEN1, "eSensor-2000 Gen 1"),
        (PID_ESENSOR_2000_GEN2, "eSensor-2000 Gen 2"),
    ):
        device = IbgSubDevice(
            did=f"00112233445566778899aabb{pid[-8:]}",
            pid=pid,
            name="eSensor-2000",
            online=True,
        )
        coordinator.data = IbgCoordinatorData(
            (device,),
            {device.did: IbgSubDeviceState(device, {"temperature": 23.7}, datetime.now(UTC))},
        )
        entity = IbgSensor(coordinator, device.did, ESENSOR_2000_GEN1_SENSORS[0])
        assert entity.device_info["model"] == expected_model
