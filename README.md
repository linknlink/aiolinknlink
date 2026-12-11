# aiolinknlink

`aiolinknlink` is an asynchronous Python client for direct local communication with LinknLink devices.

The library implements LinknLink DNA discovery, authentication, encrypted UDP transport, local multi-target radar position subscriptions, environmental and occupancy state reads, and device-verified radar configuration. It communicates directly with devices on the local network and does not require a cloud service or MQTT broker.

The included Home Assistant custom integration automatically distinguishes
supported iBG gateways, eHome/eTHS/eHub hosts, eMotion family devices, and
local infrared remote devices by their local discovery identity. The
integration exposes only the entities supported by the detected product
profile, including the reviewed iBG subdevices, eMotion environment/radar
entities, eHome/eTHS/eHub sensor entities, and local remote entities.
Existing iBG entries without a stored product-family marker remain compatible.

An Ultra2 stores one local UDP position destination. Running another position subscriber for the same device redirects updates away from the current subscriber.

Supported radar configuration includes sensitivity, trigger speed, installation mode, installation height, installation direction, Z-axis detection limits, the default absence delay, and Zone 1-4 absence delays. Every write API performs a separate device status read and raises an error when the read-back does not match.

Temperature and humidity require the optional sensor power cable. Environment reads refresh the device's ESPHome entity list so connecting or disconnecting the cable is detected after the device restarts.

The iBG client supports compact DNA discovery and authentication, optional
pre-paired local keys for locked gateways, and paginated subdevice inventory.
PID `05000100` environment/occupancy sensors, PID `31130100` seven-channel
controllers, and PID `0b150100` DTUs are supported. DTUs expose two confirmed
switches, three writable analog-input mode selects, three mode-aware analog inputs, a confirmed 0-10 V output, three
signal inputs, and electrical measurements. A persistent authenticated heartbeat
receives and acknowledges local state pushes. Gateway configuration values and
credentials are never included in public state.

## Requirements

- Python 3.11 or newer
- A supported LinknLink device connected to the local network, such as an
  iBG2 SE, eMotion-family device, eHome, eTHS, or eHub
- The client and device on the same local network

## Example

```python
import asyncio

from aiolinknlink import UltraClient, UltraPositionSubscription


async def main() -> None:
    client = UltraClient()
    device = await client.discover_host("192.168.1.8")
    session = await client.connect(device)
    subscription = UltraPositionSubscription(
        client,
        session,
        callback=lambda update: print(update.targets),
    )
    await subscription.start()
    try:
        await subscription.wait_confirmed(60)
        radar_status = await subscription.get_radar_status()
        print(radar_status.sensitivity)
        print(radar_status.z_range)
        await asyncio.sleep(60)
    finally:
        await subscription.stop()


asyncio.run(main())
```

Read supported iBG subdevice states:

```python
import asyncio

from aiolinknlink import IbgClient, IbgPushSubscription


async def main() -> None:
    client = IbgClient()
    gateway = await client.discover_host("192.168.1.10")
    session = await client.connect(gateway)
    subdevices = await client.list_subdevices(session)
    states = await client.read_supported_states(session, subdevices)
    print(states)
    subscription = IbgPushSubscription(
        client,
        session,
        subdevices,
        callback=lambda state: print(state.values),
    )
    await subscription.start()
    try:
        await asyncio.sleep(60)
    finally:
        await subscription.stop()


asyncio.run(main())
```

Supported iBG profiles include the RF environment/occupancy sensor, the
seven-channel controller, the DTU, PID `93150100` Modbus air conditioners, PID
`0f160100` Modbus multifunction sensors, PID `ff140100` Modbus
air-quality sensors, PID `35160100` and `23160100` gas hot-water boilers, PID `f7140100` Modbus frequency converters, PID `0b160100` Modbus valves, PID `9d170100` Modbus occupancy sensors, PID `bd150100` Modbus pressure sensors, PID `94150100` Modbus lighting,
PID `34150100` Modbus water meters,
PID `40160100` Modbus smart breakers, PID `ed140100` Modbus electricity meters, PID `d10f0100` DLT645 electricity
meters, PID `2b160100` RF water-cooled air-conditioner panels, PID `9b100100`
433 MHz eAC1 smart air-conditioner panels, PID `b5120100` first-generation
eSensor-2000 sensors, and PID `43160100` second-generation eSensor-2000
environmental sensors. The Home Assistant
integration exposes both air-conditioner profiles as native climate entities
with confirmed power, mode, fan-speed, and target-temperature writes.
Multifunction sensors expose temperature, carbon dioxide, humidity, and
illuminance measurements. Air-quality sensors expose temperature, humidity,
PM1, PM2.5, PM10, formaldehyde, VOC, carbon dioxide, and carbon monoxide in
the documented engineering units. Water meters expose cumulative consumption and
instantaneous volume flow when reported by the device. Electricity meters
expose the active energy, voltage, current, power, power factor, harmonic
current, frequency, overload, and Modbus diagnostic fields that the gateway
actually reports. Values stay in the engineering units already scaled by the
iBG. Smart breakers expose one switch: HA writes `pwr` and reads a successful
firmware-mapped feedback value on the next poll. If that Modbus read fails, HA
keeps the last confirmed `pwr` command instead of a stale default. DLT645 electricity meters expose the documented
active energy, phase voltage/current, active power, power factor, harmonic
current, overload, electrical-parameter, and address fields. Both
electricity-meter profiles are read-only.
eAC1 panels expose a native climate entity with confirmed power, mode,
fan-speed, and 16-30 °C target-temperature controls, plus indoor humidity, a
confirmed key-lock switch, and a device-type diagnostic.
First-generation eSensor-2000 devices expose temperature, humidity, battery,
occupancy, and physical key events for press and double-press. Second-generation
devices additionally expose illuminance and long-press events.
PID `d7140100` eight-channel light switches expose seven individual circuit
switches plus one all-on/all-off switch. The integration sends only `0` or `1`
for `mpwr`; a reported `2` means keep the existing circuit states and is never
misrepresented as an on/off value.
PID `20110100` single-channel light switches expose a confirmed `pwr1` load
switch, a confirmed `bglight` panel-backlight switch, and two separate
momentary scene-button event entities for `scenarioswitch_1` and
`scenarioswitch_2`.
PID `21110100` two-channel light switches expose confirmed `pwr1`, `pwr2`,
`bglight`, and `mpwr` controls, plus four separate momentary scene-button
event entities. As with the eight-channel profile, `mpwr=2` means keep the
current channel states and is derived from the actual channel outputs.
PID `22110100` three-channel light switches expose confirmed `pwr1` through
`pwr3`, `bglight`, and `mpwr` controls, plus six separate momentary
scene-button event entities. A reported `mpwr=2` is likewise derived from the
three actual channel outputs.

Locked gateways can reuse their existing 16-byte local key without changing the
gateway lock setting:

```python
session = await client.connect(gateway, local_key=bytes.fromhex(local_key_hex))
```

Seven-channel controller writes are restricted to `pwr1` through `pwr7` and
must be confirmed by the device response:

```python
state = await client.set_subdevice_state(session, controller, {"pwr1": True})
```

DTU writes are restricted to boolean `pwr1`/`pwr2` values, analog-input modes
`date1_type` through `date3_type` (`0` current, `1` voltage), and a `voltage`
output from 0.0 through 10.0 V in 0.1 V steps. The voltage wire value is scaled by ten,
and the normalized read-back must confirm the request:

```python
state = await client.set_subdevice_state(session, dtu, {"pwr1": True, "voltage": 7.5})
```

The repository also contains a self-contained Home Assistant custom
integration in `custom_components/linknlink`. It is intended to be installed
through HACS; the client library is bundled inside the integration, so an HA
host does not need a separate checkout or manual Python path configuration.
For local development, the same directory can be copied into the HA
configuration's `custom_components` directory.

## Home Assistant / HACS installation

After this repository is added to HACS as a custom `Integration` repository:

1. Install **LinknLink** from HACS.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration**.
4. Select **LinknLink** and enter the local IP address of an iBG, eHome, or
   eMotion device.

The integration discovers the product family locally and stores any negotiated
local key in the Home Assistant config entry. Do not copy the development
`deps/aiolinknlink` directory into a production HACS installation.

For maintainers, validate the package before creating a release:

```bash
python3 scripts/validate-hacs.py
python3 -m pytest tests/test_hacs_bundle.py
```

### Zigbee eMotion Air (ZHA quirk)

The Zigbee **eMotion Air** is not handled by this integration; it talks to
Home Assistant through ZHA. Its ZHA quirk ships alongside the integration in
`custom_components/linknlink/zha_quirks/` so HACS keeps it up to date.

To use it, point ZHA at that directory in `configuration.yaml`:

```yaml
zha:
  enable_quirks: true
  custom_quirks_path: /config/custom_components/linknlink/zha_quirks/
```

Restart Home Assistant, then remove the eMotion Air from ZHA and pair it again
so zigpy re-reads the cluster schema. Requires firmware **V1.2.7+**. The
Blueprint and Zigbee OTA firmware keep their own release path at
<https://github.com/linknlinkiot/emotionair>.

When changing `src/aiolinknlink`, refresh the HACS copy with:

```bash
python3 scripts/sync-bundled-library.py
python3 scripts/validate-hacs.py
```

The reproducible HA Container deployment, upgrade, rollback, verification, and
recovery procedure is documented in [docs/IBG_INTEGRATION.md](docs/IBG_INTEGRATION.md).

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy src
```

## License

Apache License 2.0.
