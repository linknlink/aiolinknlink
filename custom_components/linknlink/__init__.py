"""LinknLink Home Assistant integration."""

# ruff: noqa: E402

from __future__ import annotations

import re
import sys
from contextlib import suppress
from pathlib import Path
from typing import TypeAlias

# Development deployments keep the library checkout in HA's persistent
# configuration volume, so container replacement does not remove it.
_DEVELOPMENT_LIBRARY_SOURCE = Path(__file__).parents[2] / "deps" / "aiolinknlink" / "src"
_BUNDLED_LIBRARY_ROOT = Path(__file__).parent

# Internal development deployments may provide a checkout in /config/deps.
# HACS installs must use the bundled client library next to this integration;
# otherwise a stale development checkout can override a newer HACS release.
# Insert the development path first and the bundled path last so the bundled
# release wins whenever both are present.
for _library_source in (_DEVELOPMENT_LIBRARY_SOURCE, _BUNDLED_LIBRARY_ROOT):
    if _library_source.is_dir():
        with suppress(ValueError):
            sys.path.remove(str(_library_source))
        sys.path.insert(0, str(_library_source))

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from aiolinknlink import (
    PID_EHOME_HA,
    PID_EMOTION,
    PID_EREMOTE_HA,
    TYPE_EHOME_HA,
    TYPE_EMOTION,
    TYPE_EMOTION_WIRE,
    TYPE_EREMOTE_HA,
    DeviceCapability,
    EHomeClient,
    EHomeError,
    EHubClient,
    EHubError,
    EthsClient,
    EthsError,
    IbgClient,
    IbgError,
    UltraClient,
    UltraError,
)

from .ble_coordinator import MiniRemoteCoordinator
from .const import (
    CONF_DEVICE_TYPE,
    CONF_LOCAL_KEY,
    CONFIGURATION_YAML,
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
    PLATFORMS,
    QUIRKS_DIR,
    ZHA_OTA_INDEX_URL,
    ZHA_OTA_LOCAL_INDEX,
    resolve_local_key_hex,
)
from .coordinator import (
    EHomeDataUpdateCoordinator,
    EHubDataUpdateCoordinator,
    EthsDataUpdateCoordinator,
    IbgDataUpdateCoordinator,
    UltraDataUpdateCoordinator,
)

LinknLinkConfigEntry: TypeAlias = ConfigEntry[
    IbgDataUpdateCoordinator
    | UltraDataUpdateCoordinator
    | EHomeDataUpdateCoordinator
    | EthsDataUpdateCoordinator
    | EHubDataUpdateCoordinator
    | MiniRemoteCoordinator
]


async def async_setup_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up LinknLink from a config entry."""
    device_type = entry.data.get(CONF_DEVICE_TYPE, DEVICE_TYPE_IBG)
    if device_type == DEVICE_TYPE_ZHA_QUIRK:
        config_path = (
            hass.config.path("configuration.yaml")
            if hasattr(hass, "config") and hasattr(hass.config, "path")
            else CONFIGURATION_YAML
        )
        changed = await hass.async_add_executor_job(_ensure_zha_quirk_config, config_path)
        if changed:
            with suppress(Exception):
                from homeassistant.components import persistent_notification

                persistent_notification.async_create(
                    hass,
                    "LinknLink ZHA quirk and OTA provider were added to configuration.yaml. "
                    "Please restart Home Assistant to apply the changes.",
                    title="LinknLink ZHA Configuration Updated",
                    notification_id="linknlink_zha_restart_required",
                )
        return True
    if device_type == DEVICE_TYPE_BLE_MINI_REMOTE:
        return await _async_setup_ble_mini_remote_entry(hass, entry)
    if device_type == DEVICE_TYPE_REMOTE:
        return await _async_setup_remote_entry(hass, entry)
    if device_type == DEVICE_TYPE_ETHS:
        return await _async_setup_eths_entry(hass, entry)
    if device_type in {DEVICE_TYPE_EMOTION, DEVICE_TYPE_ULTRA, DEVICE_TYPE_ULTRA2}:
        return await _async_setup_ultra_entry(hass, entry)
    if device_type == DEVICE_TYPE_EHOME:
        return await _async_setup_ehome_entry(hass, entry)
    if device_type == DEVICE_TYPE_EHUB:
        return await _async_setup_ehub_entry(hass, entry)
    return await _async_setup_ibg_entry(hass, entry)


async def _async_setup_ble_mini_remote_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up a BLE-M3 Bluetooth mini remote."""
    address = str(entry.data[CONF_ADDRESS]).strip().upper()
    device_name = entry.title or f"BLE-M3 ({address})"
    coordinator = MiniRemoteCoordinator(hass, entry, address=address, device_name=device_name)
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, address)},
        connections={(dr.CONNECTION_BLUETOOTH, address)},
        name=device_name,
        manufacturer="LinknLink",
        model="BLE-M3",
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_start()
    return True


async def _async_setup_ehome_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up one eHome/EHUB Modbus TCP device."""
    client = EHomeClient()
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device)
    except EHomeError as err:
        raise ConfigEntryNotReady(f"Could not connect to eHome: {err}") from err
    coordinator = EHomeDataUpdateCoordinator(hass, client, device, session)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_setup_ehub_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up one eHub Modbus TCP gateway."""
    client = EHubClient()
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device)
    except EHubError as err:
        raise ConfigEntryNotReady(f"Could not connect to eHub: {err}") from err
    coordinator = EHubDataUpdateCoordinator(hass, client, device, session)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_setup_eths_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up one eTHS temperature/humidity sensor."""
    client = EthsClient()
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device)
    except EthsError as err:
        raise ConfigEntryNotReady(f"Could not connect to eTHS: {err}") from err
    coordinator = EthsDataUpdateCoordinator(hass, client, device, session)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_setup_ibg_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up one iBG gateway, including legacy entries without a type marker."""
    client = IbgClient()
    local_key_hex = entry.data.get(CONF_LOCAL_KEY, "")
    local_key = bytes.fromhex(local_key_hex) if local_key_hex else None
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device, local_key=local_key)
    except IbgError as err:
        raise ConfigEntryNotReady(f"Could not connect to iBG gateway: {err}") from err
    if local_key is None and session.session_key is not None:
        stored_local_key_hex = resolve_local_key_hex(local_key_hex, session.session_key)
        local_key = bytes.fromhex(stored_local_key_hex)
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_LOCAL_KEY: stored_local_key_hex},
        )
    coordinator = IbgDataUpdateCoordinator(hass, client, device, session, local_key=local_key)
    await coordinator.async_config_entry_first_refresh()
    await coordinator.async_start_push()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_setup_ultra_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up one eMotion Ultra or Ultra2."""
    client = UltraClient()
    local_key_hex = entry.data.get(CONF_LOCAL_KEY, "")
    local_key = bytes.fromhex(local_key_hex) if local_key_hex else None
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device, session_key=local_key)
    except UltraError as err:
        raise ConfigEntryNotReady(f"Could not connect to eMotion Ultra: {err}") from err
    if local_key is None and session.session_key is not None:
        stored_local_key_hex = resolve_local_key_hex(local_key_hex, session.session_key)
        local_key = bytes.fromhex(stored_local_key_hex)
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_DEVICE_TYPE: (
                    DEVICE_TYPE_EMOTION
                    if device.type_id in {TYPE_EMOTION, TYPE_EMOTION_WIRE} or device.pid.lower() == PID_EMOTION
                    else entry.data.get(CONF_DEVICE_TYPE, DEVICE_TYPE_ULTRA2)
                ),
                CONF_LOCAL_KEY: stored_local_key_hex,
            },
        )
    coordinator = UltraDataUpdateCoordinator(hass, client, device, session, local_key=local_key)
    await coordinator.async_config_entry_first_refresh()
    if DeviceCapability.LOCAL_UDP in device.capabilities:
        await coordinator.async_start_position()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_setup_remote_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Set up an eHomeHA/eRemoteHA infrared device."""
    client = UltraClient()
    local_key_hex = entry.data.get(CONF_LOCAL_KEY, "")
    local_key = bytes.fromhex(local_key_hex) if local_key_hex else None
    try:
        device = await client.discover_host(entry.data[CONF_HOST])
        session = await client.connect(device, session_key=local_key)
    except UltraError as err:
        raise ConfigEntryNotReady(f"Could not connect to infrared remote: {err}") from err
    if device.type_id not in {TYPE_EHOME_HA, TYPE_EREMOTE_HA} and device.pid.lower() not in {
        PID_EHOME_HA,
        PID_EREMOTE_HA,
    }:
        raise ConfigEntryNotReady("Configured remote is not an eHomeHA/eRemoteHA device")
    if local_key is None and session.session_key is not None:
        stored_local_key_hex = resolve_local_key_hex(local_key_hex, session.session_key)
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_LOCAL_KEY: stored_local_key_hex},
        )
    coordinator = UltraDataUpdateCoordinator(hass, client, device, session, local_key=local_key)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("linknlink", device.id)},
        name=device.name,
        manufacturer="LinknLink",
        model=device.model,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LinknLinkConfigEntry) -> bool:
    """Unload a LinknLink config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


def _find_subblock_range(lines: list[str], start: int, end: int, key: str) -> tuple[int, int, str] | None:
    """Locate a YAML sub-key within `lines[start:end]` and return (key_idx, block_end, indent)."""
    pattern = re.compile(rf"^([ \t]+){re.escape(key)}:[ \t]*(?:#.*)?$")
    for idx in range(start, end):
        match = pattern.match(lines[idx])
        if not match:
            continue
        indent = match.group(1)
        block_end = idx + 1
        for probe in range(idx + 1, end):
            stripped = lines[probe].strip()
            if not stripped or stripped.startswith("#"):
                continue
            lead = len(lines[probe]) - len(lines[probe].lstrip(" \t"))
            if lead <= len(indent):
                break
            block_end = probe + 1
        return idx, block_end, indent
    return None


def _insert_lines(lines: list[str], pos: int, new_lines: list[str]) -> None:
    """Insert `new_lines` at `pos`, ensuring the preceding line ends with a newline."""
    if pos > 0 and not lines[pos - 1].endswith("\n"):
        lines[pos - 1] += "\n"
    lines[pos:pos] = new_lines


def _format_ota_providers(indent: str, providers: list[tuple[str, str, str]]) -> list[str]:
    """Format extra_providers list items with the requested indentation."""
    lines: list[str] = []
    for p_type, key, value in providers:
        lines.append(f"{indent}- type: {p_type}\n")
        lines.append(f"{indent}  {key}: {value}\n")
    return lines


def _ensure_zha_quirk_config(config_path: str | Path = CONFIGURATION_YAML) -> bool:
    """Ensure configuration.yaml configures ZHA quirks and LinknLink OTA providers."""
    path = Path(config_path)
    if not path.exists():
        return False
    content = path.read_text(encoding="utf-8")
    has_quirks = QUIRKS_DIR in content or "custom_components/linknlink/zha_quirks" in content
    has_local_ota = ZHA_OTA_LOCAL_INDEX in content
    has_remote_ota = ZHA_OTA_INDEX_URL in content
    if has_quirks and has_local_ota and has_remote_ota:
        return False

    missing_providers: list[tuple[str, str, str]] = []
    if not has_local_ota:
        missing_providers.append(("zigpy_local", "index_file", ZHA_OTA_LOCAL_INDEX))
    if not has_remote_ota:
        missing_providers.append(("zigpy_remote", "url", ZHA_OTA_INDEX_URL))

    lines = content.splitlines(keepends=True)
    zha_idx = next(
        (i for i, line in enumerate(lines) if re.match(r"^zha:[ \t]*(?:#.*)?$", line)),
        None,
    )

    if zha_idx is None:
        if content and not content.endswith("\n"):
            content += "\n"
        provider_block = "".join(_format_ota_providers("        ", missing_providers))
        content += (
            "\n# === eMotion Air ZHA Quirk - Auto Generated ===\n"
            "zha:\n"
            "  enable_quirks: true\n"
            f"  custom_quirks_path: {QUIRKS_DIR}\n"
            "  zigpy_config:\n"
            "    ota:\n"
            "      extra_providers:\n"
            f"{provider_block}"
            "# === End eMotion Air ZHA Quirk ===\n"
        )
        path.write_text(content, encoding="utf-8")
        return True

    end_idx = len(lines)
    base_indent = "  "
    found_child_indent = False
    for idx in range(zha_idx + 1, len(lines)):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = lines[idx][: len(lines[idx]) - len(lines[idx].lstrip(" \t"))]
        if not lead:
            end_idx = idx
            break
        if not found_child_indent:
            base_indent = lead
            found_child_indent = True

    # Trim trailing blank/comment lines out of insertion point (e.g. End marker).
    insert_at = end_idx
    while insert_at > zha_idx + 1 and (
        not lines[insert_at - 1].strip() or lines[insert_at - 1].lstrip().startswith("#")
    ):
        insert_at -= 1

    changed = False
    zha_text = "".join(lines[zha_idx:end_idx])

    if not has_quirks and "custom_quirks_path:" not in zha_text:
        inject_quirks: list[str] = []
        if "enable_quirks:" not in zha_text:
            inject_quirks.append(f"{base_indent}enable_quirks: true\n")
        inject_quirks.append(f"{base_indent}custom_quirks_path: {QUIRKS_DIR}\n")
        _insert_lines(lines, zha_idx + 1, inject_quirks)
        insert_at += len(inject_quirks)
        end_idx += len(inject_quirks)
        changed = True

    if missing_providers:
        zigpy_block = _find_subblock_range(lines, zha_idx + 1, end_idx, "zigpy_config")
        if zigpy_block is None:
            _insert_lines(
                lines,
                insert_at,
                [
                    f"{base_indent}zigpy_config:\n",
                    f"{base_indent}  ota:\n",
                    f"{base_indent}    extra_providers:\n",
                    *_format_ota_providers(f"{base_indent}      ", missing_providers),
                ],
            )
            changed = True
        else:
            zigpy_idx, zigpy_end, zigpy_indent = zigpy_block
            ota_block = _find_subblock_range(lines, zigpy_idx + 1, zigpy_end, "ota")
            if ota_block is None:
                _insert_lines(
                    lines,
                    zigpy_end,
                    [
                        f"{zigpy_indent}  ota:\n",
                        f"{zigpy_indent}    extra_providers:\n",
                        *_format_ota_providers(f"{zigpy_indent}      ", missing_providers),
                    ],
                )
                changed = True
            else:
                ota_idx, ota_end, ota_indent = ota_block
                providers_block = _find_subblock_range(lines, ota_idx + 1, ota_end, "extra_providers")
                if providers_block is None:
                    _insert_lines(
                        lines,
                        ota_end,
                        [
                            f"{ota_indent}  extra_providers:\n",
                            *_format_ota_providers(f"{ota_indent}    ", missing_providers),
                        ],
                    )
                    changed = True
                else:
                    prov_idx, prov_end, prov_indent = providers_block
                    item_indent = f"{prov_indent}  "
                    for probe in range(prov_idx + 1, prov_end):
                        stripped = lines[probe].lstrip(" \t")
                        if stripped.startswith("-"):
                            item_indent = lines[probe][: len(lines[probe]) - len(stripped)]
                            break
                    _insert_lines(
                        lines,
                        prov_end,
                        _format_ota_providers(item_indent, missing_providers),
                    )
                    changed = True

    if changed:
        path.write_text("".join(lines), encoding="utf-8")
    return changed
