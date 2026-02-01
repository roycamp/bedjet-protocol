# BedJet V3 Bluetooth Protocol Specification

This document consolidates the BedJet V3 BLE protocol from two independent implementations:
- **[HA-BedJet](https://github.com/natekspencer/ha-bedjet)** - Home Assistant integration (Python)
- **[ESPHome](https://github.com/esphome/esphome/tree/dev/esphome/components/bedjet)** - ESPHome component (C++)


Where implementations agree, the specification is combined. Where they differ, both interpretations
are documented for verification. I do not have a V3 unit to test with so this specification is untested. 

---

## Overview

The BedJet V3 uses a custom Bluetooth Low Energy (BLE) GATT service for communication. The device
advertises with the name "BEDJET" and provides status notifications approximately once per second.

---

## Service and Characteristic UUIDs

All UUIDs follow the pattern: `0000XXXX-bed0-0080-aa55-4265644a6574`

### Core Characteristics (Both Implementations)

| Component | UUID | Description |
|-----------|------|-------------|
| **Service** | `00001000-bed0-0080-aa55-4265644a6574` | Main BedJet service |
| **Status** | `00002000-bed0-0080-aa55-4265644a6574` | Status notifications (notify) |
| **Name** | `00002001-bed0-0080-aa55-4265644a6574` | Device name (read) |
| **Command** | `00002004-bed0-0080-aa55-4265644a6574` | Send commands (write) |

### Additional Characteristics (HA-BedJet Only)

| Component | UUID | Description |
|-----------|------|-------------|
| **SSID** | `00002002-bed0-0080-aa55-4265644a6574` | WiFi SSID configuration |
| **Password** | `00002003-bed0-0080-aa55-4265644a6574` | WiFi password configuration |
| **BioData** | `00002005-bed0-0080-aa55-4265644a6574` | Biorhythm data |
| **BioData Full** | `00002006-bed0-0080-aa55-4265644a6574` | Extended biorhythm data |

**CCCD UUID** (for enabling notifications): `00002902-0000-1000-8000-00805f9b34fb`

### UUID Base Pattern

```
0000XXXX-bed0-0080-aa55-4265644a6574
      │    │    │    │         │
      │    │    │    │         └── "BedJet" in ASCII (42 65 64 4a 65 74)
      │    │    │    └── Magic number (0xaa55)
      │    │    └── Flags (0x0080)
      │    └── "bed0" - BedJet identifier
      └── Characteristic ID (1000, 2000-2006)
```

---

## Operating Modes

Both implementations agree on mode values:

| Mode | Value | Description | Max Duration |
|------|-------|-------------|--------------|
| `STANDBY` | `0` | Device off | - |
| `HEAT` | `1` | Heat mode | 4 hours |
| `TURBO` | `2` | Turbo heat mode | ~10 minutes |
| `EXTENDED_HEAT` | `3` | Extended heat mode | 10 hours |
| `COOL` | `4` | Cool mode (fan only) | Unlimited |
| `DRY` | `5` | Dry mode (high speed, no heat) | Unknown |
| `WAIT` | `6` | Biorhythm wait step | - |

---

## Command Protocol

Commands are sent as byte arrays to the **Command characteristic** (`00002004`).

### Command Opcodes

| Command | Opcode | HA-BedJet | ESPHome | Description |
|---------|--------|-----------|---------|-------------|
| `BUTTON` | `0x01` | ✅ | ✅ | Send button press |
| `SET_RUNTIME` | `0x02` | ✅ | ✅ | Set timer duration |
| `SET_TEMP` | `0x03` | ✅ | ✅ | Set target temperature |
| `SET_STEP` | `0x04` | ✅ | ❌ | Set biorhythm step |
| `SET_HACKS` | `0x05` | ✅ | ❌ | Set custom settings |
| `STATUS` | `0x06` | ✅ | ✅ (unused) | Request status |
| `SET_FAN` | `0x07` | ✅ | ✅ | Set fan speed |
| `SET_CLOCK` | `0x08` | ✅ | ✅ | Set device clock |
| `SET_BIO` | `0x40` | ✅ | ❌ | Write biorhythm data |
| `GET_BIO` | `0x41` | ✅ | ❌ | Read biorhythm data |

---

## Button Commands

### Common Button Codes (Both Implementations)

| Button | Code | Description |
|--------|------|-------------|
| `OFF` | `0x01` | Turn off / standby |
| `COOL` | `0x02` | Cool mode (fan only) |
| `HEAT` | `0x03` | Heat mode (4 hour limit) |
| `TURBO` | `0x04` | Turbo mode (~10 min limit) |
| `DRY` | `0x05` | Dry mode |
| `EXTENDED_HEAT` | `0x06` | Extended heat (10 hour limit) |
| `M1` | `0x20` | Memory preset 1 |
| `M2` | `0x21` | Memory preset 2 |
| `M3` | `0x22` | Memory preset 3 |
| `DEBUG_ON` | `0x40` | Enable debug mode |
| `DEBUG_OFF` | `0x41` | Disable debug mode |
| `CONNECTION_TEST` | `0x42` | Test connection |
| `UPDATE_FIRMWARE` | `0x43` | Request firmware update |
| `NOTIFY_ACK` | `0x52` | Acknowledge notification |

### Additional Button Codes (HA-BedJet Only)

> **Note:** HA-BedJet documents additional button codes not found in ESPHome.

| Button | Code | Description |
|--------|------|-------------|
| `LED_ON` | `0x46` | Enable LED ring |
| `LED_OFF` | `0x47` | Disable LED ring |
| `MUTE` | `0x48` | Mute beeps |
| `UNMUTE` | `0x49` | Unmute beeps |
| `BIORHYTHM_1` | `0x80` | Start biorhythm preset 1 |
| `BIORHYTHM_2` | `0x81` | Start biorhythm preset 2 |
| `BIORHYTHM_3` | `0x82` | Start biorhythm preset 3 |

---

## Command Formats

### Button Command (0x01)

```
Format: [0x01, button_code]
Length: 2 bytes
```

**Example:** Turn on HEAT mode → `[0x01, 0x03]`

### Set Temperature Command (0x03)

```
Format: [0x03, temp_step]
Length: 2 bytes
```

**Temperature Encoding:**
```
Encode: temp_step = celsius * 2      (ESPHome: truncates)
Encode: temp_step = round(celsius * 2)  (HA-BedJet: rounds)
Decode: celsius = temp_step / 2.0
```

**Example:** Set 25°C → `[0x03, 0x32]` (50 = 25 × 2)

### Set Fan Speed Command (0x07)

```
Format: [0x07, fan_step]
Length: 2 bytes
```

**Fan Speed Encoding:**
```
Encode: fan_step = (percentage / 5) - 1
Decode: percentage = (fan_step + 1) * 5
Range:  step 0-19 → 5%-100% in 5% increments
```

**Example:** Set 50% → `[0x07, 0x09]` (9 = 50/5 - 1)

### Set Runtime Command (0x02)

```
Format: [0x02, hours, minutes]
Length: 3 bytes
```

**Example:** Set 2h 30m → `[0x02, 0x02, 0x1E]`

### Set Clock Command (0x08)

```
Format: [0x08, hour, minute]
Length: 3 bytes
```

**Constraints:** Hour 0-23 (24-hour format), Minute 0-59

**Example:** Set 14:30 → `[0x08, 0x0E, 0x1E]`

### Get BioData Command (0x41) - HA-BedJet Only

```
Format: [0x41, request_type, tag]
Length: 3 bytes
```

| Request Type | Code | Description |
|--------------|------|-------------|
| `DEVICE_NAME` | `0x00` | Get device name |
| `MEMORY_NAMES` | `0x01` | Get M1/M2/M3 preset names |
| `BIORHYTHM_NAMES` | `0x04` | Get biorhythm preset names |
| `FIRMWARE_VERSIONS` | `0x20` | Get firmware version |

---

## Status Packet Format

> **Important:** The two implementations interpret the status packet differently.
> ESPHome's interpretation appears more thorough and accurate, documenting partial
> packet handling and a larger packet structure.

### Packet Size Difference

| Aspect | HA-BedJet | ESPHome |
|--------|-----------|---------|
| **Documented Size** | 20 bytes | 32 bytes |
| **Partial Packet Handling** | No | Yes |
| **Header Interpretation** | Fixed `0x59 0x0B 0x02` | Format flags |

### Header Interpretation Difference

| Byte | HA-BedJet | ESPHome |
|------|-----------|---------|
| 0 | Header (`0x59`) | `is_partial` flag (0 or 1) |
| 1 | Header (`0x0B`) | `packet_format` (`0x56` for V3) |
| 2 | Header (`0x02`) | `expecting_length` |
| 3 | Unknown | `packet_type` (`0x01` for status) |

> **Note:** ESPHome's interpretation explains partial packet handling for packets
> exceeding BLE MTU. When byte[0] = 1, additional data must be read from the
> status characteristic directly.

### Packet Format Detection (ESPHome)

```cpp
// V3 status packet identification:
if (data[1] == 0x56 && data[3] == 0x01) {
    // Valid V3 status packet
}
```

### Common Status Fields (Bytes 4-18)

Both implementations agree on these field locations:

| Byte | Field | Encoding |
|------|-------|----------|
| 4 | Time remaining (hours) | 0-24 |
| 5 | Time remaining (minutes) | 0-59 |
| 6 | Time remaining (seconds) | 0-59 |
| 7 | Current temperature | `value / 2` = °C |
| 8 | Target temperature | `value / 2` = °C |
| 9 | Operating mode | See mode table (0-6) |
| 10 | Fan step | `(value + 1) * 5` = % |
| 11 | Max runtime hours | 0-24 |
| 12 | Max runtime minutes | 0-59 |
| 13 | Minimum temperature | `value / 2` = °C |
| 14 | Maximum temperature | `value / 2` = °C |
| 15-16 | Turbo time remaining | Big-endian 16-bit (seconds) |
| 17 | Ambient temperature | `value / 2` = °C |
| 18 | Shutdown reason | Enum value |

### Extended Status Fields (ESPHome Only, Bytes 19-31)

> **Note:** ESPHome documents additional fields beyond byte 18 that require
> partial packet handling to receive.

| Byte | Field | Description |
|------|-------|-------------|
| 19 | Unknown | Typically `0x01` |
| 20 | Unknown | Typically `0x81` |
| 21 | Unknown | Typically `0x01` |
| 22 | Dual zone flags | Bit 1 = is_dual_zone |
| 23-25 | Unknown | Reserved |
| 26 | Update phase | `0x18`=conn test OK, `0x1a`=no update needed |
| 27 | Device flags | See flags table below |
| 28 | Bio sequence step | Current biorhythm step number |
| 29 | Notification code | See notification types |
| 30-31 | Unknown | Reserved |

### Device Flags Location Difference

| Flag | HA-BedJet Location | ESPHome Location |
|------|-------------------|------------------|
| Dual zone | Byte 11, Bit 2 | Byte 22, Bit 1 |
| Connection test passed | Byte 12, Bit 6 | Byte 27, Bit 5 (0x20) |
| LEDs enabled | Byte 12, Bit 5 | Byte 27, Bit 4 (0x10) |
| Units setup | Byte 12, Bit 3 | Byte 27, Bit 2 (0x04) |
| Beeps muted | Byte 12, Bit 1 | Byte 27, Bit 0 (0x01) |

> **Note:** HA-BedJet reads device flags from a separate 11-byte "device status"
> characteristic read (not notifications), which may explain the location difference.
> ESPHome reads them from the extended notification packet.

### Device Flags (ESPHome Byte 27)

```
Bit 7: unused
Bit 6: unused
Bit 5: conn_test_passed (0x20)
Bit 4: leds_enabled (0x10)
Bit 3: unused
Bit 2: units_setup (0x04)
Bit 1: unused
Bit 0: beeps_muted (0x01)
```

### Notification Types

| Type | Value | Description |
|------|-------|-------------|
| `NONE` | `0` | No notification |
| `CLEAN_FILTER` | `1` | Clean air filter reminder |
| `UPDATE_AVAILABLE` | `2` | Firmware update available |
| `UPDATE_FAILED` | `3` | Firmware update failed |
| `BIO_FAIL_CLOCK_NOT_SET` | `4` | Clock not set for biorhythm |
| `BIO_FAIL_TOO_LONG` | `5` | Biorhythm steps too long |

### Notification Location Difference

| Implementation | Notification Byte |
|----------------|-------------------|
| HA-BedJet | Byte 18 |
| ESPHome | Byte 29 |

> **Note:** HA-BedJet treats byte 18 as notification, while ESPHome treats it as
> shutdown_reason and places notification at byte 29. ESPHome's interpretation
> appears more accurate based on the extended packet structure.

---

## Temperature Encoding

Both implementations agree on the core encoding:

| Operation | Formula |
|-----------|---------|
| **Celsius to bytes** | `temp_step = celsius * 2` |
| **Bytes to Celsius** | `celsius = temp_step / 2.0` |
| **Bytes to Fahrenheit** | `fahrenheit = 0.9 * temp_step + 32` (ESPHome) |

### Valid Ranges (ESPHome Validation)

```
Target temp:  38-86 (19°C - 43°C / 66°F - 109°F)
Actual temp:  1-100 (0.5°C - 50°C)
Ambient temp: 1-100 (0.5°C - 50°C)
```

### Temperature Examples

| Temp Step | Celsius | Fahrenheit |
|-----------|---------|------------|
| 38 | 19.0°C | 66.2°F |
| 50 | 25.0°C | 77.0°F |
| 60 | 30.0°C | 86.0°F |
| 72 | 36.0°C | 96.8°F |
| 86 | 43.0°C | 109.4°F |

---

## Fan Speed Encoding

Both implementations agree:

| Step | Percentage |
|------|------------|
| 0 | 5% |
| 1 | 10% |
| ... | ... |
| 9 | 50% |
| ... | ... |
| 19 | 100% |

**Formulas:**
```
step_to_percent = (fan_step + 1) * 5
percent_to_step = (percentage / 5) - 1
```

---

## Partial Packet Handling (ESPHome)

> **Note:** This is documented in ESPHome but not implemented in HA-BedJet.

When the status packet exceeds BLE MTU (~20 bytes), the device sends a partial
notification with `is_partial = 1` (byte 0). The remaining bytes must be read
directly from the status characteristic.

### Flow

1. Receive notification on status characteristic
2. Check if `data[0] == 1` (is_partial)
3. If partial, perform GATT read on status characteristic
4. Merge read data at offset where notification ended

```cpp
void decode_extra(const uint8_t *data, uint16_t length) {
    uint8_t offset = last_buffer_size;  // Where notification ended (~20)
    memcpy(buffer + offset, data, length);
}
```

---

## Connection Parameters

| Parameter | HA-BedJet | ESPHome |
|-----------|-----------|---------|
| Disconnect timeout | 60 sec | Not specified |
| Stale data threshold | 60 sec | Not specified |
| Update interval | 15 sec | Not specified |
| Notify throttle | Not specified | 15 sec |
| Notify warn threshold | Not specified | 300 sec (5 min) |
| Status timeout | Not specified | 900 sec (15 min) |
| Status packet rate | ~1 sec | ~200-300 ms (throttled) |

---

## Connection Flow

1. **Scan** for devices advertising name "BEDJET"
2. **Connect** via BLE
3. **Discover services** and characteristics
4. **Enable notifications** on Status characteristic (`00002000`)
5. **Read device name** from Name characteristic (`00002001`)
6. **Receive status** packets via notifications
7. **Handle partial packets** by reading status characteristic if needed (ESPHome)
8. **Send commands** to Command characteristic (`00002004`)
9. **Auto-disconnect** after inactivity timeout

---

## Debug Packets (ESPHome)

The BedJet can send debug packets with format `0x05` (vs `0x56` for status):

```cpp
if (data[1] == 0x05 || data[3] == 0x02) {
    // Debug packet
    // data[4] = temp setting 1 (temp_step)
    // data[5] = temp setting 2 (temp_step)
    // data[6] = air temp (temp_step)
}
```

---

## Implementation Features Comparison

| Feature | HA-BedJet | ESPHome |
|---------|-----------|---------|
| Status notifications | ✅ | ✅ |
| Partial packet handling | ❌ | ✅ |
| Temperature jitter reduction | ✅ | ❌ |
| WiFi configuration | ✅ | ❌ |
| Biorhythm commands | ✅ | ❌ |
| LED control buttons | ✅ | ❌ |
| Mute control buttons | ✅ | ❌ |
| Debug packet parsing | ❌ | ✅ |
| Firmware version reading | ✅ | ❌ |
| Memory preset names | ✅ | ❌ |
| Climate platform | ✅ | ✅ |
| Fan platform | ✅ | ✅ |
| Sensor platform | ❌ | ✅ |

---

## Recommendations

1. **Verify header interpretation** - Capture actual packets to confirm whether
   byte 0 is a fixed `0x59` or a partial packet flag.

2. **Implement partial packet handling** - If the device sends >20 byte status
   packets, HA-BedJet should implement ESPHome's partial packet logic.

3. **Reconcile flag locations** - Verify where device flags (LED, mute, etc.)
   are located. The difference may be due to HA-BedJet reading from a separate
   device status read vs ESPHome reading from extended notifications.

4. **Use accurate Fahrenheit formula** - ESPHome uses `0.9 * temp + 32` 

---
