#!/usr/bin/env python3
"""
BedJet V2 Control Script

A comprehensive CLI tool for controlling BedJet V2 devices via Bluetooth LE.
Works on macOS and Linux using the bleak library.

Protocol verified via iOS PacketLogger capture on 2026-01-30.
Key formulas:
  - Temperature: temp_byte = fahrenheit × 0.75
  - Fan encoding: step × 5 = percent
  - Status byte 3: temp (bits 0-6) + LED flag (bit 7)
  - Status byte 8: mute flag (bit 7)

Usage:
    python bedjet_v2_control.py status              # Monitor status continuously
    python bedjet_v2_control.py heat                # Toggle heat mode
    python bedjet_v2_control.py cool                # Toggle cool mode
    python bedjet_v2_control.py turbo               # Toggle turbo mode
    python bedjet_v2_control.py off                 # Turn off
    python bedjet_v2_control.py fan up              # Increase fan by 5%
    python bedjet_v2_control.py fan down            # Decrease fan by 5%
    python bedjet_v2_control.py fan <percent>       # Set fan to specific percentage
    python bedjet_v2_control.py temp <fahrenheit>   # Set temperature in heat mode
    python bedjet_v2_control.py settings <option>   # Control beeps/LEDs
"""

import argparse
import asyncio
import sys
from datetime import timedelta
from typing import Optional

# Bleak import is deferred to allow --help and test commands to work without it
BLEAK_AVAILABLE = False
BleakClient = None
BleakScanner = None
BleakGATTCharacteristic = None

def _import_bleak():
    """Import bleak library. Call before using BLE features."""
    global BLEAK_AVAILABLE, BleakClient, BleakScanner, BleakGATTCharacteristic
    if BLEAK_AVAILABLE:
        return True
    try:
        from bleak import BleakClient as _BleakClient, BleakScanner as _BleakScanner
        from bleak.backends.characteristic import BleakGATTCharacteristic as _BleakGATTCharacteristic
        BleakClient = _BleakClient
        BleakScanner = _BleakScanner
        BleakGATTCharacteristic = _BleakGATTCharacteristic
        BLEAK_AVAILABLE = True
        return True
    except ImportError:
        print("Error: bleak library is required for BLE operations.")
        print("Install with: pip install bleak")
        return False


# =============================================================================
# BedJet V2 Protocol Constants
# =============================================================================

# BLE UUIDs
BEDJET_SERVICE_UUID = "49535343-fe7d-4ae5-8fa9-9fafd205e455"
BEDJET_RX_UUID = "49535343-8841-43f4-a8d4-ecbe34729bb3"  # Write to this
BEDJET_TX_UUID = "49535343-1e4d-4bd9-ba61-23c647249616"  # Receive notifications

# Command Structure: 58 02 <type> <param> <checksum>
CMD_PREFIX = bytes([0x58, 0x02])

# Command Types
CMD_TYPE_MODE = 0x01      # Mode toggles
CMD_TYPE_TEMP = 0x07      # Temperature setting
CMD_TYPE_SETTINGS = 0x11  # Beeps/LEDs settings

# Mode Parameters (for CMD_TYPE_MODE)
MODE_TURBO = 0x01
MODE_HEAT = 0x02
MODE_COOL = 0x03
MODE_FAN_UP = 0x04
MODE_FAN_DOWN = 0x05

# Settings Parameters (for CMD_TYPE_SETTINGS) - bitmask
SETTINGS_DEFAULTS = 0x00    # Beeps ON, LEDs ON
SETTINGS_SILENT = 0x01      # Beeps OFF
SETTINGS_NO_LEDS = 0x02     # LEDs OFF
SETTINGS_BOTH_OFF = 0x03    # Both OFF

# Status Packet Constants
STATUS_HEADER = bytes([0x59, 0x0b])
STATUS_PACKET_LENGTH = 14

# Mode Byte Values (from status byte 5)
MODE_OFF_VALUE = 0x00
MODE_TURBO_VALUE = 0x01
MODE_HEAT_VALUES = (0x02, 0x03, 0x04)  # HEAT uses multiple state values
MODE_HEAT_VALUE = 0x04  # Legacy compatibility
MODE_COOL_MIN = 0x90  # COOL mode range (verified via PacketLogger)
MODE_COOL_MAX = 0xAF  # Upper range includes long timer values


# =============================================================================
# Checksum Calculation
# =============================================================================

def calculate_checksum(data: bytes) -> int:
    """
    Calculate the BedJet checksum for a command.

    The checksum is calculated as: (255 - sum of all bytes) mod 256
    This is equivalent to XOR with 0xFF or bitwise NOT.

    Args:
        data: Command bytes without checksum

    Returns:
        Single byte checksum value
    """
    return (255 - sum(data)) & 0xFF


def build_command(cmd_type: int, param: int) -> bytes:
    """
    Build a complete BedJet command with checksum.

    Args:
        cmd_type: Command type byte (0x01, 0x07, 0x11, etc.)
        param: Command parameter byte

    Returns:
        Complete 5-byte command with checksum
    """
    cmd = CMD_PREFIX + bytes([cmd_type, param])
    checksum = calculate_checksum(cmd)
    return cmd + bytes([checksum])


def verify_checksum(data: bytes) -> bool:
    """
    Verify that a command's checksum is correct.

    With checksum = 255 - sum(body), verify: sum(body) + checksum == 255

    Args:
        data: Complete command including checksum

    Returns:
        True if checksum is valid
    """
    return (sum(data) & 0xFF) == 0xFF


# =============================================================================
# Pre-built Commands (for reference and verification)
# =============================================================================

# Mode Commands - verified
CMD_TURBO = build_command(CMD_TYPE_MODE, MODE_TURBO)      # 58 02 01 01 a3
CMD_HEAT = build_command(CMD_TYPE_MODE, MODE_HEAT)        # 58 02 01 02 a2
CMD_COOL = build_command(CMD_TYPE_MODE, MODE_COOL)        # 58 02 01 03 a1
CMD_FAN_UP = build_command(CMD_TYPE_MODE, MODE_FAN_UP)    # 58 02 01 04 a0
CMD_FAN_DOWN = build_command(CMD_TYPE_MODE, MODE_FAN_DOWN) # 58 02 01 05 9f

# Settings Commands - verified
CMD_SETTINGS_DEFAULT = build_command(CMD_TYPE_SETTINGS, SETTINGS_DEFAULTS)    # 58 02 11 00 94
CMD_SETTINGS_SILENT = build_command(CMD_TYPE_SETTINGS, SETTINGS_SILENT)       # 58 02 11 01 93
CMD_SETTINGS_NO_LEDS = build_command(CMD_TYPE_SETTINGS, SETTINGS_NO_LEDS)     # 58 02 11 02 92
CMD_SETTINGS_BOTH_OFF = build_command(CMD_TYPE_SETTINGS, SETTINGS_BOTH_OFF)   # 58 02 11 03 91


# =============================================================================
# Temperature Conversion
# =============================================================================

def fahrenheit_to_temp_byte(fahrenheit: float) -> int:
    """
    Convert Fahrenheit temperature to BedJet BYTE5 encoding (for extended commands).

    Encoding: temp_byte = fahrenheit × 0.75
    Note: This is used for BYTE5 in extended commands, NOT for SET_TEMP command!

    Args:
        fahrenheit: Temperature in Fahrenheit (72-104°F app range)

    Returns:
        Encoded temperature byte for BYTE5
    """
    temp_byte = int(fahrenheit * 0.75)
    return max(0, min(255, temp_byte))


def fahrenheit_to_set_temp_byte(fahrenheit: float) -> int:
    """
    Convert Fahrenheit temperature to BedJet SET_TEMP command byte.

    Encoding (verified 2026-01-31): temp_byte = (fahrenheit - 32) / 0.9
    This is the inverse of STATUS decoding: temp_f = byte × 0.9 + 32

    Args:
        fahrenheit: Temperature in Fahrenheit (72-104°F app range)

    Returns:
        Encoded temperature byte for SET_TEMP command
    """
    temp_byte = int((fahrenheit - 32.0) / 0.9)
    return max(0, min(255, temp_byte))


def temp_byte_to_fahrenheit(temp_byte: int) -> float:
    """
    Convert BedJet BYTE5 temperature byte back to Fahrenheit.

    Inverse of: temp_byte = fahrenheit × 0.75
    So: fahrenheit = temp_byte / 0.75 = temp_byte × 4/3

    Args:
        temp_byte: Encoded temperature byte (BYTE5 encoding)

    Returns:
        Temperature in Fahrenheit
    """
    fahrenheit = temp_byte * 4.0 / 3.0
    return fahrenheit


def build_temp_command(fahrenheit: float) -> bytes:
    """
    Build a temperature setting command.

    Uses SET_TEMP encoding: temp_byte = (fahrenheit - 32) / 0.9

    Args:
        fahrenheit: Target temperature in Fahrenheit

    Returns:
        Complete temperature command with checksum
    """
    temp_byte = fahrenheit_to_set_temp_byte(fahrenheit)
    return build_command(CMD_TYPE_TEMP, temp_byte)


def build_extended_command(*args) -> bytes:
    """
    Build an extended command (10 bytes) with checksum.

    Extended format: 58 07 0E [MODE] [STEP] [BYTE5] [HOURS] [MINS] [BYTE8] [CHECKSUM]
    """
    cmd = bytes(args)
    checksum = calculate_checksum(cmd)
    return cmd + bytes([checksum])


def decode_long_timer_seconds(timer_high: int, timer_low: int) -> int:
    """
    Decode long timer where byte5/byte6 carry hours + Q6 minutes.

    Format: high nibble of byte5 = hours, low 12 bits = minutes * 64.
    """
    hours = (timer_high >> 4) & 0x0F
    sub_raw = ((timer_high & 0x0F) << 8) | (timer_low & 0xFF)
    sub_secs = (sub_raw * 60 + 32) // 64
    return hours * 3600 + sub_secs


def max_heat_run_minutes(temp_f: int, fan_percent: int) -> int:
    """
    Return max allowed runtime (minutes) for HEAT mode based on app UI.
    Temps <= 92F allow 12h at all fan speeds. Temps >= 104F use 104F limits.
    """
    if fan_percent < 10:
        fan_percent = 10
    if temp_f <= 92:
        return 12 * 60
    if temp_f >= 104:
        temp_f = 104

    limits = {
        93: [(80, 4 * 60), (10, 12 * 60)],
        94: [(70, 4 * 60), (10, 12 * 60)],
        95: [(60, 4 * 60), (10, 12 * 60)],
        96: [(60, 4 * 60), (10, 12 * 60)],
        97: [(50, 4 * 60), (30, 6 * 60), (10, 12 * 60)],
        98: [(50, 4 * 60), (30, 6 * 60), (10, 12 * 60)],
        99: [(60, 2 * 60), (40, 4 * 60), (10, 6 * 60)],
        100: [(60, 2 * 60), (40, 4 * 60), (10, 6 * 60)],
        101: [(60, 1 * 60), (40, 2 * 60), (30, 4 * 60), (10, 6 * 60)],
        102: [(50, 1 * 60), (40, 2 * 60), (30, 4 * 60), (10, 6 * 60)],
        103: [(50, 1 * 60), (40, 2 * 60), (30, 4 * 60), (10, 6 * 60)],
        104: [(50, 1 * 60), (30, 2 * 60), (10, 4 * 60)],
    }

    for min_fan, minutes in limits.get(temp_f, []):
        if fan_percent >= min_fan:
            return minutes
    return 0


def build_fan_command_cool(percent: int, temp_f: int = 72, hours: int = 10, minutes: int = 0) -> bytes:
    """
    Build a COOL mode fan command with timer preservation.

    Command format: 58 07 0E 03 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
    """
    step = max(1, min(20, percent // 5))
    byte5 = fahrenheit_to_temp_byte(temp_f) + 0x80
    return build_extended_command(0x58, 0x07, 0x0E, 0x03, step, byte5, hours, minutes, 0x37)


def build_fan_command_heat(percent: int, temp_f: int = 72, hours: int = 0, minutes: int = 19) -> bytes:
    """
    Build a HEAT mode fan command with timer preservation.

    Command format: 58 07 0E 02 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
    """
    step = max(1, min(20, percent // 5))
    byte5 = fahrenheit_to_temp_byte(temp_f) + 0x80
    return build_extended_command(0x58, 0x07, 0x0E, 0x02, step, byte5, hours, minutes, 0x33)


def build_fan_command_turbo(percent: int, temp_f: int = 72, hours: int = 0, minutes: int = 4) -> bytes:
    """
    Build a TURBO mode fan command with timer preservation.

    Command format: 58 07 0E 01 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
    """
    step = max(1, min(20, percent // 5))
    byte5 = fahrenheit_to_temp_byte(temp_f) + 0x80
    return build_extended_command(0x58, 0x07, 0x0E, 0x01, step, byte5, hours, minutes, 0x27)


def build_timer_command(mode: int, fan_percent: int, temp_f: int, hours: int, minutes: int) -> bytes:
    """
    Build a timer command using the extended format.

    Command format: 58 07 0E [MODE] [STEP] [BYTE5] [HOURS] [MINUTES] 00 [CHECKSUM]
    """
    step = max(1, min(20, fan_percent // 5))
    byte5 = fahrenheit_to_temp_byte(temp_f) + 0x80
    return build_extended_command(0x58, 0x07, 0x0E, mode, step, byte5, hours, minutes, 0x00)


# =============================================================================
# Status Parsing
# =============================================================================

class BedJetStatus:
    """Parsed BedJet status information."""

    def __init__(self, raw_data: bytes):
        self.raw = raw_data
        self.valid = self._parse()

    def _parse(self) -> bool:
        """Parse the raw status data.

        Status packet format (verified via iOS PacketLogger 2026-01-30):
          Byte 3: Actual temp (bits 0-6) + LED flag (bit 7, inverted: 1=OFF)
          Byte 4: Mode-dependent (fan level or target temp)
          Byte 5: Mode/timer nibble (use byte4 fan ranges for COOL/HEAT detection)
          Byte 6: Timer low byte
          Byte 8: Mute flag (bit 7, inverted: 1=muted)
        """
        if len(self.raw) < STATUS_PACKET_LENGTH:
            return False
        if self.raw[0:2] != STATUS_HEADER:
            return False

        # Byte 3: Contains BOTH temperature AND LED status (verified via PacketLogger)
        # Bit 7 (0x80): LED flag (0 = LEDs ON, 1 = LEDs OFF)
        # Bits 0-6: Actual temperature raw value
        self.led_off = (self.raw[3] & 0x80) != 0
        temp_raw = self.raw[3] & 0x7F  # Mask off LED bit to get temp

        # Actual air temp formula: temp_f = tempRaw * 0.9 + 32
        self.air_temp_f = temp_raw * 0.9 + 32.0

        # Byte 5: Mode/timer nibble (not reliable for long timers)
        mode_byte = self.raw[5]
        self.mode_byte = mode_byte

        # Byte 4: Mode-dependent value
        byte4 = self.raw[4]
        # Byte 7: Target temp + zone flag (bit7)
        byte7 = self.raw[7] if len(self.raw) > 7 else 0
        self.zone_high = (byte7 & 0x80) != 0

        # Byte 8: Mute flag (verified via PacketLogger)
        # Bit 7 (0x80): Mute status (0 = sounds ON, 1 = muted)
        self.muted = (self.raw[8] & 0x80) != 0 if len(self.raw) > 8 else False

        # Parse mode based on byte4 ranges:
        # - COOL mode: byte4 = 97-116 (fan 5-100% encoded as (byte4 - 96) * 5)
        # - HEAT mode: byte4 = 65-84 (fan 5-100% encoded as (byte4 - 64) * 5)
        # Note: byte5 is NOT reliable for long timers because it carries hours/minutes.

        is_cool = 97 <= byte4 <= 116
        is_heat = 65 <= byte4 <= 84
        is_turbo_fan = 0x21 <= byte4 <= 0x34
        # Fan byte ranges take precedence because mode byte carries timer data in long timers.
        is_turbo = (not is_cool and not is_heat) and (
            is_turbo_fan or mode_byte == MODE_TURBO_VALUE or mode_byte in MODE_HEAT_VALUES
        )

        if is_cool:
            self.mode = "COOL"
            # Fan percent from byte 4: (byte4 - 96) * 5
            self.fan_percent = (byte4 - 96) * 5
            self.target_temp_f = None
            # Long timer: hours + Q6 minutes
            self.timer_seconds = decode_long_timer_seconds(mode_byte, self.raw[6])
        elif is_heat:
            self.mode = "HEAT"
            self.fan_percent = (byte4 - 64) * 5
            if len(self.raw) > 7:
                self.target_temp_f = (self.raw[7] & 0x7F) * 0.9 + 32.0
            else:
                self.target_temp_f = None
            # Long timer: hours + Q6 minutes
            self.timer_seconds = decode_long_timer_seconds(mode_byte, self.raw[6])
        elif is_turbo:
            self.mode = "TURBO"
            if is_turbo_fan:
                self.fan_percent = (byte4 - 0x20) * 5
            else:
                self.fan_percent = 100
            self.target_temp_f = 109.0
            # Turbo appears to use the same long-timer encoding in bytes 5-6
            self.timer_seconds = decode_long_timer_seconds(mode_byte, self.raw[6])
        elif mode_byte == MODE_OFF_VALUE:
            self.mode = "OFF"
            self.fan_percent = None
            self.target_temp_f = None
            self.timer_seconds = 0
        else:
            # Non-COOL/HEAT/TURBO modes: byte 5 is mode, byte 6 is timer
            self._parse_mode(mode_byte)
            self.timer_seconds = self.raw[6] if len(self.raw) > 6 else 0

        return True

    def _parse_mode(self, mode_byte: int):
        """Parse the mode byte to determine current mode."""
        if mode_byte == MODE_OFF_VALUE:
            self.mode = "OFF"
        elif mode_byte == MODE_TURBO_VALUE:
            self.mode = "TURBO"
        elif mode_byte in MODE_HEAT_VALUES:
            self.mode = "HEAT"
        elif MODE_COOL_MIN <= mode_byte <= MODE_COOL_MAX:
            self.mode = "COOL"  # or HEAT with long timer (handled above)
        else:
            self.mode = f"UNKNOWN(0x{mode_byte:02x})"

    def __str__(self) -> str:
        if not self.valid:
            return f"Invalid status data: {self.raw.hex()}"

        lines = [
            "=" * 50,
            "BedJet Status",
            "=" * 50,
            f"  Mode: {self.mode}",
            f"  Air Temperature: {self.air_temp_f:.1f}°F",
        ]

        if self.target_temp_f is not None:
            lines.append(f"  Target Temperature: {self.target_temp_f:.1f}°F")

        if self.fan_percent is not None:
            lines.append(f"  Fan Speed: {self.fan_percent}%")

        if hasattr(self, "zone_high"):
            lines.append(f"  Zone: {'High' if self.zone_high else 'Low'}")

        if self.timer_seconds > 0:
            td = timedelta(seconds=self.timer_seconds)
            lines.append(f"  Timer Remaining: {td}")
        else:
            lines.append("  Timer: Not running")

        # Settings status (verified via PacketLogger)
        lines.append(f"  Sounds: {'Muted' if self.muted else 'On'}")
        lines.append(f"  LEDs: {'Off' if self.led_off else 'On'}")

        lines.append(f"  Raw: {self.raw.hex(' ')}")
        lines.append("=" * 50)

        return "\n".join(lines)


# =============================================================================
# BedJet Controller Class
# =============================================================================

class BedJetController:
    """Controller for BedJet V2 devices."""

    def __init__(self, address: Optional[str] = None):
        self.address = address
        self.client: Optional[BleakClient] = None
        self.last_status: Optional[BedJetStatus] = None
        self._status_event = asyncio.Event()

    async def discover(self, timeout: float = 10.0) -> Optional[str]:
        """
        Discover BedJet devices.

        Args:
            timeout: Discovery timeout in seconds

        Returns:
            Device address if found, None otherwise
        """
        if not _import_bleak():
            return None

        print(f"Scanning for BedJet devices ({timeout}s timeout)...")

        devices = await BleakScanner.discover(
            timeout=timeout,
            return_adv=True
        )

        bedjet_devices = []
        for device, adv_data in devices.values():
            name = device.name or adv_data.local_name or ""
            if "bedjet" in name.lower():
                bedjet_devices.append((device, name))
                print(f"  Found: {name} ({device.address})")

        if not bedjet_devices:
            # Check for devices advertising our service UUID
            for device, adv_data in devices.values():
                if BEDJET_SERVICE_UUID.lower() in [
                    str(uuid).lower() for uuid in (adv_data.service_uuids or [])
                ]:
                    name = device.name or device.address
                    bedjet_devices.append((device, name))
                    print(f"  Found by service UUID: {name} ({device.address})")

        if not bedjet_devices:
            print("No BedJet devices found.")
            return None

        # Return first found device
        return bedjet_devices[0][0].address

    async def connect(self) -> bool:
        """
        Connect to the BedJet device.

        Returns:
            True if connection successful
        """
        if not _import_bleak():
            return False

        if not self.address:
            self.address = await self.discover()
            if not self.address:
                return False

        print(f"Connecting to {self.address}...")

        try:
            self.client = BleakClient(self.address)
            await self.client.connect()
            print(f"Connected: {self.client.is_connected}")
            return self.client.is_connected
        except Exception as e:
            print(f"Connection failed: {e}")
            return False

    async def disconnect(self):
        """Disconnect from the device."""
        if self.client and self.client.is_connected:
            await self.client.disconnect()
            print("Disconnected.")

    def _notification_handler(self, characteristic: BleakGATTCharacteristic, data: bytearray):
        """Handle incoming notifications from the device."""
        data_bytes = bytes(data)

        # Check if this is a status packet
        if len(data_bytes) >= STATUS_PACKET_LENGTH and data_bytes[:2] == STATUS_HEADER:
            self.last_status = BedJetStatus(data_bytes)
            self._status_event.set()

    async def start_notifications(self):
        """Start receiving notifications from the device."""
        if not self.client or not self.client.is_connected:
            print("Not connected.")
            return False

        try:
            await self.client.start_notify(BEDJET_TX_UUID, self._notification_handler)
            print("Notifications started.")
            return True
        except Exception as e:
            print(f"Failed to start notifications: {e}")
            return False

    async def stop_notifications(self):
        """Stop receiving notifications."""
        if self.client and self.client.is_connected:
            try:
                await self.client.stop_notify(BEDJET_TX_UUID)
            except Exception:
                pass

    async def send_command(self, cmd: bytes) -> bool:
        """
        Send a command to the BedJet.

        Args:
            cmd: Complete command bytes including checksum

        Returns:
            True if command sent successfully
        """
        if not self.client or not self.client.is_connected:
            print("Not connected.")
            return False

        if not verify_checksum(cmd):
            print(f"Warning: Invalid checksum in command: {cmd.hex()}")

        try:
            print(f"Sending: {cmd.hex(' ')}")
            await self.client.write_gatt_char(BEDJET_RX_UUID, cmd)
            return True
        except Exception as e:
            print(f"Failed to send command: {e}")
            return False

    async def wait_for_status(self, timeout: float = 5.0) -> Optional[BedJetStatus]:
        """
        Wait for a status update.

        Args:
            timeout: Maximum time to wait

        Returns:
            BedJetStatus if received, None on timeout
        """
        self._status_event.clear()
        try:
            await asyncio.wait_for(self._status_event.wait(), timeout=timeout)
            return self.last_status
        except asyncio.TimeoutError:
            return None

    # High-level command methods
    async def set_turbo(self) -> bool:
        """Toggle TURBO mode."""
        return await self.send_command(CMD_TURBO)

    async def set_heat(self) -> bool:
        """Toggle HEAT mode."""
        return await self.send_command(CMD_HEAT)

    async def set_cool(self) -> bool:
        """Toggle COOL mode."""
        return await self.send_command(CMD_COOL)

    async def fan_up(self) -> bool:
        """Increase fan speed by 5%."""
        return await self.send_command(CMD_FAN_UP)

    async def fan_down(self) -> bool:
        """Decrease fan speed by 5%."""
        return await self.send_command(CMD_FAN_DOWN)

    async def set_temperature(self, fahrenheit: float) -> bool:
        """Set target temperature for HEAT mode."""
        if fahrenheit < 72 or fahrenheit > 104:
            print("Temperature must be between 72 and 104F.")
            return False
        cmd = build_temp_command(fahrenheit)
        print(f"Temperature {fahrenheit}°F -> byte 0x{fahrenheit_to_temp_byte(fahrenheit):02x}")
        return await self.send_command(cmd)

    async def set_settings(self, option: str) -> bool:
        """
        Set beeps/LEDs settings.

        Args:
            option: One of 'defaults', 'beeps', 'leds', 'both'
        """
        commands = {
            'defaults': CMD_SETTINGS_DEFAULT,      # Beeps ON, LEDs ON
            'beeps': CMD_SETTINGS_SILENT,          # Beeps OFF (silent)
            'leds': CMD_SETTINGS_NO_LEDS,          # LEDs OFF
            'both': CMD_SETTINGS_BOTH_OFF,         # Both OFF
        }

        if option not in commands:
            print(f"Unknown settings option: {option}")
            print(f"Valid options: {', '.join(commands.keys())}")
            return False

        return await self.send_command(commands[option])

    async def set_fan_percent(self, target_percent: int) -> bool:
        """
        Set fan to a specific percentage using direct command.

        This uses the extended command format and preserves the current timer.
        Mode-aware: uses appropriate command for COOL, HEAT, or TURBO.

        Args:
            target_percent: Target fan percentage (5-100 in steps of 5)
        """
        # Validate target (5-100 in 5% steps)
        if target_percent < 5 or target_percent > 100:
            print("Fan percent must be between 5 and 100.")
            return False
        if target_percent % 5 != 0:
            print("Fan percent must be a multiple of 5.")
            return False

        # Get current status to determine mode and timer
        await self.start_notifications()
        await asyncio.sleep(0.5)

        status = self.last_status
        if not status or not status.valid:
            print("Could not read current status, using defaults.")
            # Default to COOL mode with 10h timer
            cmd = build_fan_command_cool(target_percent, 72, 10, 0)
            return await self.send_command(cmd)

        # Extract timer from status
        hours = 10
        minutes = 0
        temp_f = 72
        if hasattr(status, 'timer_seconds') and status.timer_seconds > 0:
            total_mins = status.timer_seconds // 60
            hours = total_mins // 60
            minutes = total_mins % 60

        if hasattr(status, 'target_temp_f') and status.target_temp_f:
            temp_f = int(status.target_temp_f)

        # Build mode-appropriate command
        if status.mode == "COOL":
            cmd = build_fan_command_cool(target_percent, temp_f, hours, minutes)
            mode_name = "COOL"
        elif status.mode == "TURBO":
            cmd = build_fan_command_turbo(target_percent, temp_f, hours, minutes)
            mode_name = "TURBO"
        else:
            # HEAT or unknown
            cmd = build_fan_command_heat(target_percent, temp_f, hours, minutes)
            mode_name = "HEAT"

        print(f"Setting fan to {target_percent}% ({mode_name} mode, preserving {hours}h{minutes}m timer)...")
        return await self.send_command(cmd)

    async def set_timer(self, hours: int, minutes: int) -> bool:
        """Set the auto-shutoff timer using the extended command format."""
        if hours < 0 or minutes < 0 or minutes > 59:
            print(f"Invalid timer: {hours}h{minutes}m")
            return False

        total_minutes = hours * 60 + minutes
        if total_minutes > 12 * 60:
            print("Timer exceeds 12h maximum.")
            return False

        await self.start_notifications()
        await asyncio.sleep(0.5)

        status = self.last_status
        if not status or not status.valid:
            print("Could not read current status.")
            return False

        mode = status.mode
        fan_percent = status.fan_percent if status.fan_percent else 50
        temp_f = int(status.target_temp_f + 0.5) if status.target_temp_f else 72
        if temp_f > 104:
            temp_f = 104
        if temp_f < 72:
            temp_f = 72

        if mode == "COOL":
            cmd = build_timer_command(0x03, fan_percent, temp_f, hours, minutes)
        elif mode == "TURBO":
            if total_minutes not in (0, 5, 10):
                print("Turbo timer must be 5 or 10 minutes.")
                return False
            cmd = build_timer_command(0x01, 100, 109, hours, minutes)
        else:
            # HEAT or unknown -> treat as HEAT
            max_minutes = max_heat_run_minutes(temp_f, fan_percent)
            if total_minutes > 0 and max_minutes and total_minutes > max_minutes:
                print(f"Timer exceeds HEAT max ({max_minutes//60}h{max_minutes%60}m) for {temp_f}F at {fan_percent}% fan.")
                return False
            cmd = build_timer_command(0x02, fan_percent, temp_f, hours, minutes)

        return await self.send_command(cmd)


# =============================================================================
# CLI Implementation
# =============================================================================

async def cmd_status(controller: BedJetController, args):
    """Monitor BedJet status continuously."""
    if not await controller.connect():
        return 1

    try:
        if not await controller.start_notifications():
            return 1

        print("Monitoring status (Ctrl+C to stop)...\n")

        while True:
            status = await controller.wait_for_status(timeout=5.0)
            if status:
                print(f"\r{status}")
            else:
                print("Waiting for status update...")
            await asyncio.sleep(0.5)

    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        await controller.stop_notifications()
        await controller.disconnect()

    return 0


async def cmd_heat(controller: BedJetController, args):
    """Toggle HEAT mode."""
    if not await controller.connect():
        return 1

    try:
        if await controller.set_heat():
            print("HEAT command sent.")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_cool(controller: BedJetController, args):
    """Toggle COOL mode."""
    if not await controller.connect():
        return 1

    try:
        if await controller.set_cool():
            print("COOL command sent.")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_turbo(controller: BedJetController, args):
    """Toggle TURBO mode."""
    if not await controller.connect():
        return 1

    try:
        if await controller.set_turbo():
            print("TURBO command sent.")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_off(controller: BedJetController, args):
    """Turn off the BedJet."""
    if not await controller.connect():
        return 1

    try:
        # Read current mode and toggle it off
        await controller.start_notifications()
        await asyncio.sleep(0.5)

        status = controller.last_status
        if status and status.valid and status.mode != "OFF":
            # Send the current mode command again to toggle off
            if status.mode == "HEAT":
                await controller.set_heat()
            elif status.mode == "COOL":
                await controller.set_cool()
            elif status.mode == "TURBO":
                await controller.set_turbo()
            print(f"Toggled {status.mode} mode off.")
        else:
            print("Already off or could not determine mode.")

        return 0
    finally:
        await controller.stop_notifications()
        await controller.disconnect()


async def cmd_fan(controller: BedJetController, args):
    """Adjust fan speed."""
    if not await controller.connect():
        return 1

    try:
        if args.direction == "up":
            if await controller.fan_up():
                print("Fan UP (+5%) command sent.")
                return 0
        elif args.direction == "down":
            if await controller.fan_down():
                print("Fan DOWN (-5%) command sent.")
                return 0
        else:
            # Try to parse as percentage
            try:
                percent = int(args.direction)
                if percent < 5 or percent > 100:
                    print("Fan percent must be between 5 and 100.")
                    return 1
                if percent % 5 != 0:
                    print("Fan percent must be a multiple of 5.")
                    return 1
                if await controller.set_fan_percent(percent):
                    print(f"Fan set to {percent}%.")
                    return 0
            except ValueError:
                print(f"Invalid fan argument: {args.direction}")
                print("Use 'up', 'down', or a percentage (5-100)")
                return 1
        return 1
    finally:
        await controller.stop_notifications()
        await controller.disconnect()


async def cmd_temp(controller: BedJetController, args):
    """Set temperature for HEAT mode."""
    if not await controller.connect():
        return 1

    try:
        temp = args.fahrenheit
        if temp < 72 or temp > 104:
            print("Temperature must be between 72 and 104°F.")
            return 1

        if await controller.set_temperature(temp):
            print(f"Temperature set to {temp}°F.")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_timer(controller: BedJetController, args):
    """Set auto-shutoff timer."""
    if not await controller.connect():
        return 1

    try:
        parts = args.duration
        hours = 0
        minutes = 0

        if len(parts) == 1:
            if ":" in parts[0]:
                h_str, m_str = parts[0].split(":", 1)
                hours = int(h_str)
                minutes = int(m_str)
            else:
                total_minutes = int(parts[0])
                hours = total_minutes // 60
                minutes = total_minutes % 60
        elif len(parts) == 2:
            hours = int(parts[0])
            minutes = int(parts[1])
        else:
            print("Invalid timer arguments. Use minutes, H:M, or H M.")
            return 1

        if await controller.set_timer(hours, minutes):
            print(f"Timer set to {hours}h{minutes}m.")
            return 0
        return 1
    finally:
        await controller.stop_notifications()
        await controller.disconnect()


async def cmd_settings(controller: BedJetController, args):
    """Control beeps and LEDs settings."""
    if not await controller.connect():
        return 1

    try:
        option_map = {
            'beeps': ('beeps', 'Beeps disabled (silent mode)'),
            'leds': ('leds', 'LEDs disabled'),
            'both': ('both', 'Beeps and LEDs disabled'),
            'defaults': ('defaults', 'Beeps and LEDs enabled (defaults)'),
        }

        if args.option not in option_map:
            print(f"Unknown option: {args.option}")
            print(f"Valid options: {', '.join(option_map.keys())}")
            return 1

        opt, desc = option_map[args.option]
        if await controller.set_settings(opt):
            print(f"Settings updated: {desc}")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_test(controller: BedJetController, args):
    """Test checksum calculations."""
    print("=" * 60)
    print("BedJet V2 Protocol Verification")
    print("=" * 60)
    print()

    # Expected commands from protocol spec (verified via iOS PacketLogger 2026-01-30)
    expected_cmds = {
        "TURBO": ("58 02 01 01 a3", CMD_TURBO),
        "HEAT": ("58 02 01 02 a2", CMD_HEAT),
        "COOL": ("58 02 01 03 a1", CMD_COOL),
        "Fan UP (+5%)": ("58 02 01 04 a0", CMD_FAN_UP),
        "Fan DOWN (-5%)": ("58 02 01 05 9f", CMD_FAN_DOWN),
        "Settings: Defaults": ("58 02 11 00 94", CMD_SETTINGS_DEFAULT),
        "Settings: Silent": ("58 02 11 01 93", CMD_SETTINGS_SILENT),
        "Settings: No LEDs": ("58 02 11 02 92", CMD_SETTINGS_NO_LEDS),
        "Settings: Both Off": ("58 02 11 03 91", CMD_SETTINGS_BOTH_OFF),
        # Temperature: temp_byte = F × 0.75 (verified)
        "Temp 72F": ("58 02 07 36 68", build_temp_command(72)),  # 72*0.75=54=0x36
        "Temp 80F": ("58 02 07 3c 62", build_temp_command(80)),  # 80*0.75=60=0x3C
        "Temp 100F": ("58 02 07 4b 53", build_temp_command(100)), # 100*0.75=75=0x4B
    }

    print("Command Verification:")
    print("-" * 60)
    all_ok = True
    for name, (expected_hex, actual) in expected_cmds.items():
        expected = bytes.fromhex(expected_hex.replace(" ", ""))
        status = "OK" if actual == expected else "MISMATCH"
        if status == "MISMATCH":
            all_ok = False
        print(f"  {name:22s}: {actual.hex(' ')} [{status}]")

    print()
    print("Temperature Encoding Table:")
    print("-" * 60)
    for temp_f in range(72, 105, 4):
        temp_byte = fahrenheit_to_temp_byte(temp_f)
        cmd = build_temp_command(temp_f)
        reverse_f = temp_byte_to_fahrenheit(temp_byte)
        print(f"  {temp_f:3d}°F -> 0x{temp_byte:02x} -> {cmd.hex(' ')}  (decode: {reverse_f:.1f}°F)")

    print()
    if all_ok:
        print("All commands verified correctly!")
    else:
        print("WARNING: Some commands do not match expected values!")

    print("=" * 60)
    return 0


async def cmd_scan(controller: BedJetController, args):
    """Scan for BedJet devices."""
    address = await controller.discover(timeout=args.timeout if hasattr(args, 'timeout') else 10.0)
    if address:
        print(f"\nUse this address with -a option: {address}")
        return 0
    return 1


async def cmd_raw(controller: BedJetController, args):
    """Send a raw hex command."""
    if not await controller.connect():
        return 1

    try:
        # Parse hex string (remove spaces)
        hex_str = args.hex.replace(" ", "").replace("0x", "")
        try:
            cmd = bytes.fromhex(hex_str)
        except ValueError:
            print(f"Invalid hex string: {args.hex}")
            return 1

        if len(cmd) < 4:
            print("Command too short (minimum 4 bytes: 58 02 type param)")
            return 1

        # Verify or add checksum
        if len(cmd) == 4:
            checksum = calculate_checksum(cmd)
            cmd = cmd + bytes([checksum])
            print(f"Added checksum: 0x{checksum:02x}")

        if not verify_checksum(cmd):
            print(f"Warning: Checksum verification failed")
            expected = calculate_checksum(cmd[:-1])
            print(f"  Expected checksum: 0x{expected:02x}, got: 0x{cmd[-1]:02x}")

        if await controller.send_command(cmd):
            print("Command sent successfully.")
            return 0
        return 1
    finally:
        await controller.disconnect()


async def cmd_debug(controller: BedJetController, args):
    """Debug mode showing raw status packets."""
    if not await controller.connect():
        return 1

    try:
        if not await controller.start_notifications():
            return 1

        print("DEBUG MODE - Showing raw status packets")
        print("Press Ctrl+C to stop")
        print()
        print("Byte positions: 0  1  2  3  4  5  6  7  8  9 10 11 12 13")
        print("                hdr      tmp b4 mode timer   flags")
        print("-" * 70)

        def debug_handler(characteristic, data: bytearray):
            data_bytes = bytes(data)
            ts = __import__('time').strftime('%H:%M:%S')

            if len(data_bytes) >= 14 and data_bytes[:2] == STATUS_HEADER:
                # Parse key fields (verified via PacketLogger 2026-01-30)
                # Byte 3: temp (bits 0-6) + LED flag (bit 7)
                led_off = (data_bytes[3] & 0x80) != 0
                temp_raw = data_bytes[3] & 0x7F
                temp_f = temp_raw * 0.9 + 32  # Corrected formula
                b4 = data_bytes[4]
                mode_byte = data_bytes[5]
                b6 = data_bytes[6]
                b8 = data_bytes[8] if len(data_bytes) > 8 else 0
                muted = (b8 & 0x80) != 0

                # Determine mode
                is_cool = 97 <= b4 <= 116
                is_heat = 65 <= b4 <= 84
                is_turbo_fan = 0x21 <= b4 <= 0x34
                # Fan byte ranges take precedence because mode byte carries timer data in long timers.
                is_turbo = (not is_cool and not is_heat) and (
                    is_turbo_fan or mode_byte == 0x01 or mode_byte in (0x02, 0x03, 0x04)
                )

                if is_cool:
                    mode_name = "COOL"
                    timer_secs = decode_long_timer_seconds(mode_byte, b6)
                    fan_pct = (b4 - 96) * 5
                    detail = f"fan={fan_pct}% timer={timer_secs//60}m{timer_secs%60}s"
                elif is_heat:
                    mode_name = "HEAT"
                    timer_secs = decode_long_timer_seconds(mode_byte, b6)
                    detail = f"fan={(b4-64)*5}% timer={timer_secs//60}m{timer_secs%60}s"
                elif is_turbo:
                    mode_name = "TURBO"
                    timer_secs = decode_long_timer_seconds(mode_byte, b6)
                    if is_turbo_fan:
                        fan_pct = (b4 - 0x20) * 5
                        detail = f"fan={fan_pct}% timer={timer_secs//60}m{timer_secs%60}s"
                    else:
                        detail = f"timer={timer_secs//60}m{timer_secs%60}s"
                elif mode_byte == 0x00:
                    mode_name = "OFF"
                    detail = f"b4={b4}"
                else:
                    mode_name = f"0x{mode_byte:02x}"
                    detail = f"b4={b4}"

                flags = f"LED:{'OFF' if led_off else 'ON'} Snd:{'MUTE' if muted else 'ON'}"
                print(f"[{ts}] {data_bytes.hex(' ')} | {mode_name:5} temp={temp_f:.0f}F {detail} {flags}")
            else:
                print(f"[{ts}] {data_bytes.hex(' ')} | (non-status)")

        # Replace handler temporarily
        original_handler = controller._notification_handler
        await controller.client.stop_notify(BEDJET_TX_UUID)
        await controller.client.start_notify(BEDJET_TX_UUID, debug_handler)

        # Run until interrupted
        while True:
            await asyncio.sleep(1)

    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        await controller.stop_notifications()
        await controller.disconnect()

    return 0


def main():
    parser = argparse.ArgumentParser(
        description="BedJet V2 Control Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s scan                Scan for BedJet devices
  %(prog)s status              Monitor device status
  %(prog)s heat                Toggle heat mode
  %(prog)s cool                Toggle cool mode
  %(prog)s turbo               Toggle turbo mode
  %(prog)s off                 Turn off the device
  %(prog)s fan up              Increase fan by 5%%
  %(prog)s fan down            Decrease fan by 5%%
  %(prog)s fan 75              Set fan to 75%% (5%% steps)
  %(prog)s temp 90             Set temperature to 90°F (72-104)
  %(prog)s timer 90            Set timer to 90 minutes
  %(prog)s timer 1:30          Set timer to 1h30m
  %(prog)s settings beeps      Disable beeps (silent)
  %(prog)s settings leds       Disable LEDs
  %(prog)s settings both       Disable both
  %(prog)s settings defaults   Enable beeps and LEDs
  %(prog)s raw "58 02 01 01"   Send raw command (auto-adds checksum)
  %(prog)s test                Test checksum calculations
        """
    )

    parser.add_argument(
        "-a", "--address",
        help="BedJet Bluetooth address (auto-discover if not specified)"
    )

    subparsers = parser.add_subparsers(dest="command", help="Command to execute")

    # Status command
    subparsers.add_parser("status", help="Monitor device status")

    # Mode commands
    subparsers.add_parser("heat", help="Toggle HEAT mode")
    subparsers.add_parser("cool", help="Toggle COOL mode")
    subparsers.add_parser("turbo", help="Toggle TURBO mode")
    subparsers.add_parser("off", help="Turn off the device")

    # Fan command
    fan_parser = subparsers.add_parser("fan", help="Adjust fan speed (5-100, step 5)")
    fan_parser.add_argument(
        "direction",
        help="'up', 'down', or percentage (5-100, step 5)"
    )

    # Fan aliases
    fan_set_parser = subparsers.add_parser("set-fan", help="Alias: set fan to percentage")
    fan_set_parser.add_argument(
        "direction",
        help="percentage (5-100, step 5)"
    )
    fan_set_parser2 = subparsers.add_parser("fan-set", help="Alias: set fan to percentage")
    fan_set_parser2.add_argument(
        "direction",
        help="percentage (5-100, step 5)"
    )

    # Temperature command
    temp_parser = subparsers.add_parser("temp", help="Set temperature (HEAT mode)")
    temp_parser.add_argument(
        "fahrenheit",
        type=float,
        help="Temperature in Fahrenheit (72-104)"
    )

    # Timer command
    timer_parser = subparsers.add_parser("timer", help="Set auto-shutoff timer")
    timer_parser.add_argument(
        "duration",
        nargs="+",
        help="Minutes, H:M, or H M"
    )

    # Settings command
    settings_parser = subparsers.add_parser("settings", help="Control beeps/LEDs")
    settings_parser.add_argument(
        "option",
        choices=["beeps", "leds", "both", "defaults"],
        help="Settings option"
    )

    # Test command
    subparsers.add_parser("test", help="Test checksum calculations")

    # Scan command
    scan_parser = subparsers.add_parser("scan", help="Scan for BedJet devices")
    scan_parser.add_argument(
        "-t", "--timeout",
        type=float,
        default=10.0,
        help="Scan timeout in seconds (default: 10)"
    )

    # Raw command
    raw_parser = subparsers.add_parser("raw", help="Send raw hex command")
    raw_parser.add_argument(
        "hex",
        help="Hex bytes to send (e.g., '58 02 01 01 a3' or '58020101a3')"
    )

    # Debug command
    subparsers.add_parser("debug", help="Debug mode showing raw status packets")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    # Create controller
    controller = BedJetController(address=args.address)

    # Command dispatch
    commands = {
        "status": cmd_status,
        "heat": cmd_heat,
        "cool": cmd_cool,
        "turbo": cmd_turbo,
        "off": cmd_off,
        "fan": cmd_fan,
        "set-fan": cmd_fan,
        "fan-set": cmd_fan,
        "temp": cmd_temp,
        "timer": cmd_timer,
        "settings": cmd_settings,
        "test": cmd_test,
        "scan": cmd_scan,
        "raw": cmd_raw,
        "debug": cmd_debug,
    }

    if args.command in commands:
        return asyncio.run(commands[args.command](controller, args))
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
