"""BLE-M3 mini remote advertisement and HID report protocol helpers."""

from __future__ import annotations

from collections.abc import Iterable

from ..models import PID_BLE_MINI_REMOTE, MiniRemoteKey

MINI_REMOTE_NAME = "BLE-M3"
MINI_REMOTE_PID = PID_BLE_MINI_REMOTE
MINI_REMOTE_APPEARANCE = 0x03C1

HID_SERVICE_UUID = "00001812-0000-1000-8000-00805f9b34fb"
HID_REPORT_CHAR_UUID = "00002a4d-0000-1000-8000-00805f9b34fb"
HID_REPORT_REF_DESC_UUID = "00002908-0000-1000-8000-00805f9b34fb"
HID_REPORT_TYPE_INPUT = 1

REPORT_ID_MOUSE_BUTTON = 4
REPORT_ID_MOUSE_MOTION = 5
TARGET_INPUT_REPORT_IDS = frozenset({REPORT_ID_MOUSE_BUTTON, REPORT_ID_MOUSE_MOTION})

MIN_KEY_OK = 0x00000001
MIN_KEY_PRE_OK = 0x00E830A0
MIN_KEY_LEFT = 0x00118028
MIN_KEY_RIGHT = 0x00118FAE
MIN_KEY_UP = 0x00003002
MIN_KEY_DOWN = 0x00EC403C
MIN_KEY_POWER = 0x00FE100A

MINI_REMOTE_RAW_ADV = bytes(
    [
        0x02,
        0x01,
        0x05,
        0x03,
        0x02,
        0x12,
        0x18,
        0x03,
        0x19,
        0xC1,
        0x03,
        0x07,
        0x09,
        0x42,
        0x4C,
        0x45,
        0x2D,
        0x4D,
        0x33,
    ]
)

_DIRECT_MOTION_KEYS: dict[int, MiniRemoteKey] = {
    MIN_KEY_UP: MiniRemoteKey.UP,
    MIN_KEY_DOWN: MiniRemoteKey.DOWN,
    MIN_KEY_LEFT: MiniRemoteKey.LEFT,
    MIN_KEY_RIGHT: MiniRemoteKey.RIGHT,
    MIN_KEY_POWER: MiniRemoteKey.POWER,
}


def normalize_uuid(uuid: str) -> str:
    """Normalize a 16-bit or 128-bit Bluetooth UUID string to lowercase 128-bit form."""
    cleaned = uuid.strip().lower()
    if len(cleaned) == 4:
        return f"0000{cleaned}-0000-1000-8000-00805f9b34fb"
    return cleaned


def is_mini_remote_advertisement(
    *,
    local_name: str | None = None,
    service_uuids: Iterable[str] = (),
    appearance: int | None = None,
) -> bool:
    """Return True if parsed BLE advertisement metadata identifies a BLE-M3 remote."""
    if (local_name or "").strip() != MINI_REMOTE_NAME:
        return False
    if appearance is not None and appearance != MINI_REMOTE_APPEARANCE:
        return False
    normalized_uuids = {normalize_uuid(uuid) for uuid in service_uuids if uuid.strip()}
    if normalized_uuids and HID_SERVICE_UUID not in normalized_uuids:
        return False
    return True


def matches_mini_remote_raw_adv(adv_data: bytes) -> bool:
    """Return True if raw BLE advertising bytes match the BLE-M3 signature."""
    return adv_data == MINI_REMOTE_RAW_ADV


def parse_report_reference(data: bytes) -> tuple[int, int]:
    """Parse a 2-byte HID Report Reference (0x2908) into (report_id, report_type)."""
    if len(data) != 2:
        raise ValueError(f"expected 2-byte HID Report Reference, got {len(data)}")
    return data[0], data[1]


class MiniRemoteKeyDecoder:
    """Stateful decoder for BLE-M3 HID notification payloads."""

    def __init__(self) -> None:
        self._last_value: int | None = None

    def reset(self) -> None:
        """Clear prior frame state across reconnects."""
        self._last_value = None

    def decode(
        self,
        data: bytes | bytearray | memoryview,
        *,
        report_id: int | None = None,
    ) -> MiniRemoteKey | None:
        """Decode one HID notification payload into a MiniRemoteKey if triggered."""
        raw = bytes(data)
        if len(raw) not in (2, 3, 4):
            return None

        value = int.from_bytes(raw, "little")
        if value == MIN_KEY_OK:
            matched = self._last_value == MIN_KEY_PRE_OK and report_id in (None, REPORT_ID_MOUSE_BUTTON)
            self._last_value = value
            return MiniRemoteKey.OK if matched else None

        self._last_value = value
        if report_id not in (None, REPORT_ID_MOUSE_MOTION):
            return None
        return _DIRECT_MOTION_KEYS.get(value)
