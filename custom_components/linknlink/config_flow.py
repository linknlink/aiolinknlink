"""Config flow for local LinknLink devices."""

from __future__ import annotations

import asyncio
import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak, async_discovered_service_info
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from aiolinknlink import (
    PID_EHOME_HA,
    PID_EMOTION,
    PID_EREMOTE_HA,
    PID_ULTRA,
    TYPE_EHOME_HA,
    TYPE_EMOTION,
    TYPE_EMOTION_WIRE,
    TYPE_EREMOTE_HA,
    TYPE_ULTRA,
    EHomeClient,
    EHomeConnectionError,
    EHomeDevice,
    EHomeError,
    EHubClient,
    EHubConnectionError,
    EHubDevice,
    EHubError,
    EthsClient,
    EthsConnectionError,
    EthsDevice,
    EthsError,
    IbgClient,
    IbgConnectionError,
    IbgDevice,
    IbgError,
    UltraClient,
    UltraConnectionError,
    UltraDevice,
    UltraError,
    is_mini_remote_advertisement,
)

from .const import (
    CONF_DEVICE_TYPE,
    CONF_LOCAL_KEY,
    DEVICE_TYPE_BLE_MINI_REMOTE,
    DEVICE_TYPE_EHOME,
    DEVICE_TYPE_EHUB,
    DEVICE_TYPE_EMOTION,
    DEVICE_TYPE_ETHS,
    DEVICE_TYPE_IBG,
    DEVICE_TYPE_REMOTE,
    DEVICE_TYPE_ULTRA,
    DEVICE_TYPE_ULTRA2,
    DEVICE_TYPE_ZHA_QUIRK,
    DOMAIN,
    resolve_local_key_hex,
)


class LinknLinkConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure a local LinknLink device."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show a menu to choose device type."""
        return self.async_show_menu(
            step_id="user",
            menu_options={
                "device": "Connect to a LinknLink device",
                "ble_mini_remote": "Connect a BLE-M3 Bluetooth mini remote",
                "zha_quirk": "Zigbee eMotion Air quirk setup (no device needed)",
            },
            description_placeholders={},
        )

    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle setup for a physical device by host address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            local_key_hex = user_input.get(CONF_LOCAL_KEY, "").strip().lower()
            try:
                if local_key_hex and (
                    len(local_key_hex) != 32 or any(c not in "0123456789abcdef" for c in local_key_hex)
                ):
                    errors[CONF_LOCAL_KEY] = "invalid_local_key"
                    raise ValueError
                device = await _discover_device(host)
                if isinstance(device, IbgDevice):
                    client = IbgClient()
                    session = await client.connect(
                        device, local_key=bytes.fromhex(local_key_hex) if local_key_hex else None
                    )
                    await client.list_subdevices(session)
                    stored_local_key_hex = resolve_local_key_hex(local_key_hex, session.session_key)
                    entry_data = {
                        CONF_HOST: device.ip,
                        CONF_DEVICE_TYPE: DEVICE_TYPE_IBG,
                        **({CONF_LOCAL_KEY: stored_local_key_hex} if stored_local_key_hex else {}),
                    }
                elif isinstance(device, EthsDevice):
                    entry_data = {
                        CONF_HOST: device.ip,
                        CONF_DEVICE_TYPE: DEVICE_TYPE_ETHS,
                    }
                elif isinstance(device, EHomeDevice):
                    entry_data = {
                        CONF_HOST: device.ip,
                        CONF_DEVICE_TYPE: DEVICE_TYPE_EHOME,
                    }
                elif isinstance(device, EHubDevice):
                    entry_data = {
                        CONF_HOST: device.ip,
                        CONF_DEVICE_TYPE: DEVICE_TYPE_EHUB,
                    }
                else:
                    client = UltraClient()
                    session = await client.connect(
                        device,
                        session_key=bytes.fromhex(local_key_hex) if local_key_hex else None,
                    )
                    stored_local_key_hex = resolve_local_key_hex(local_key_hex, session.session_key)
                    entry_data = {
                        CONF_HOST: device.ip,
                        CONF_DEVICE_TYPE: (
                            DEVICE_TYPE_REMOTE
                            if device.type_id in {TYPE_EHOME_HA, TYPE_EREMOTE_HA}
                            or device.pid.lower() in {PID_EHOME_HA, PID_EREMOTE_HA}
                            else (
                                DEVICE_TYPE_EMOTION
                                if device.type_id in {TYPE_EMOTION, TYPE_EMOTION_WIRE}
                                or device.pid.lower() == PID_EMOTION
                                else (
                                    DEVICE_TYPE_ULTRA
                                    if device.type_id == TYPE_ULTRA or device.pid.lower() == PID_ULTRA
                                    else DEVICE_TYPE_ULTRA2
                                )
                            )
                        ),
                        **({CONF_LOCAL_KEY: stored_local_key_hex} if stored_local_key_hex else {}),
                    }
            except ValueError:
                pass
            except (
                IbgConnectionError,
                UltraConnectionError,
                EHomeConnectionError,
                EthsConnectionError,
                EHubConnectionError,
            ):
                errors["base"] = "cannot_connect"
            except (IbgError, UltraError, EHomeError, EthsError, EHubError):
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(device.id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: device.ip})
                return self.async_create_entry(
                    title=f"{device.model} ({device.ip})",
                    data=entry_data,
                )
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Optional(CONF_LOCAL_KEY, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        """Handle Bluetooth auto-discovery for a BLE-M3 mini remote."""
        if not is_mini_remote_advertisement(
            local_name=discovery_info.name,
            service_uuids=discovery_info.service_uuids,
            appearance=getattr(discovery_info.advertisement, "appearance", None),
        ):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(format_mac(discovery_info.address))
        self._abort_if_unique_id_configured()
        self._discovery_info = discovery_info
        name = discovery_info.name or "BLE-M3"
        self.context["title_placeholders"] = {"name": f"{name} ({discovery_info.address})"}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm adding a discovered BLE-M3 mini remote."""
        if self._discovery_info is None:
            return self.async_abort(reason="not_supported")
        name = self._discovery_info.name or "BLE-M3"
        address = self._discovery_info.address.upper()
        if user_input is not None:
            return self.async_create_entry(
                title=f"{name} ({address})",
                data={
                    CONF_ADDRESS: address,
                    CONF_DEVICE_TYPE: DEVICE_TYPE_BLE_MINI_REMOTE,
                },
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": name, "address": address},
        )

    async def async_step_ble_mini_remote(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle manual or discovered setup for a BLE-M3 mini remote."""
        errors: dict[str, str] = {}
        if user_input is not None:
            normalized = _normalize_mac_address(str(user_input.get(CONF_ADDRESS, "")))
            if normalized is None:
                errors[CONF_ADDRESS] = "invalid_mac"
            else:
                await self.async_set_unique_id(format_mac(normalized))
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"BLE-M3 ({normalized})",
                    data={
                        CONF_ADDRESS: normalized,
                        CONF_DEVICE_TYPE: DEVICE_TYPE_BLE_MINI_REMOTE,
                    },
                )
        discovered_options: list[SelectOptionDict] = []
        seen_addresses: set[str] = set()
        for info in async_discovered_service_info(self.hass, connectable=True):
            if not is_mini_remote_advertisement(
                local_name=info.name,
                service_uuids=info.service_uuids,
                appearance=getattr(info.advertisement, "appearance", None),
            ):
                continue
            addr = info.address.upper()
            if addr in seen_addresses:
                continue
            seen_addresses.add(addr)
            label = f"{info.name or 'BLE-M3'} ({addr})"
            discovered_options.append(SelectOptionDict(value=addr, label=label))
        if discovered_options:
            address_selector: Any = SelectSelector(
                SelectSelectorConfig(
                    options=discovered_options,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
        else:
            address_selector = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
        default_addr = (
            str(user_input.get(CONF_ADDRESS, "")).strip()
            if user_input is not None
            else (discovered_options[0]["value"] if discovered_options else "")
        )
        return self.async_show_form(
            step_id="ble_mini_remote",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS, default=default_addr): address_selector}),
            errors=errors,
        )

    async def async_step_zha_quirk(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle Zigbee eMotion Air quirk setup (no physical device needed)."""
        await self.async_set_unique_id("linknlink_zha_quirk")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(
                title="eMotion Air ZHA Quirk",
                data={
                    CONF_HOST: "",
                    CONF_DEVICE_TYPE: DEVICE_TYPE_ZHA_QUIRK,
                },
            )
        return self.async_show_form(step_id="zha_quirk")


async def _discover_device(host: str) -> IbgDevice | UltraDevice | EHomeDevice | EthsDevice | EHubDevice:
    """Detect one supported device without assuming its product family."""
    discovery_tasks = {
        asyncio.create_task(IbgClient().discover_host(host)),
        asyncio.create_task(UltraClient().discover_host(host)),
    }
    discovery_errors: list[Exception] = []
    ibg_result: IbgDevice | Exception | None = None
    ultra_result: UltraDevice | Exception | None = None
    try:
        while discovery_tasks:
            done, discovery_tasks = await asyncio.wait(discovery_tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                try:
                    result = task.result()
                except Exception as err:  # Discovery of one protocol must not block another.
                    discovery_errors.append(err)
                    if isinstance(err, IbgError):
                        ibg_result = err
                    elif isinstance(err, UltraError):
                        ultra_result = err
                    continue
                if isinstance(result, IbgDevice):
                    return result
                if isinstance(result, UltraDevice):
                    return result
    finally:
        for task in discovery_tasks:
            task.cancel()
        if discovery_tasks:
            await asyncio.gather(*discovery_tasks, return_exceptions=True)

    if ibg_result is None:
        ibg_result = next((error for error in discovery_errors if isinstance(error, IbgError)), None)
    if ultra_result is None:
        ultra_result = next((error for error in discovery_errors if isinstance(error, UltraError)), None)
    # eTHS and eHub share the base Modbus map. Probe eTHS first because its
    # threshold block provides the distinguishing product signature; eHub is
    # used as the fallback for hosts without that block.
    for discover in (EthsClient().discover_host, EHubClient().discover_host, EHomeClient().discover_host):
        try:
            return await discover(host)
        except (EHomeError, EthsError, EHubError):
            pass
    if isinstance(ibg_result, IbgConnectionError) and isinstance(ultra_result, UltraConnectionError):
        raise IbgConnectionError(f"no supported LinknLink device found at {host}")
    for result in (ibg_result, ultra_result):
        if isinstance(result, (IbgError, UltraError)):
            raise result
    raise IbgConnectionError(f"no supported LinknLink device found at {host}")


def _normalize_mac_address(raw_address: str) -> str | None:
    """Normalize a Bluetooth MAC address into uppercase AA:BB:CC:DD:EE:FF form."""
    hex_only = re.sub(r"[^0-9a-fA-F]", "", raw_address.strip())
    if len(hex_only) != 12:
        return None
    upper = hex_only.upper()
    return ":".join(upper[idx : idx + 2] for idx in range(0, 12, 2))
