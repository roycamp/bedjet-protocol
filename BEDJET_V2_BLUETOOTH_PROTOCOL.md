# BedJet V2 Protocol Specification

This document captures the reverse-engineered BLE protocol for BedJet V2 devices.

## Device Information

| Property | Value |
|----------|-------|
| Device Name | BEDJET |
| BLE Address (macOS UUID) | `XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX` |
| Classic BT MAC | `XX:XX:XX:XX:XX:XX` (device-specific; not used by app) |
| Bluetooth Chip | ISSC (Microchip) BT5050 |
| Hardware Revision | `5050_SPP` |
| Communication | BLE (ISSC Transparent UART) |

## BLE Service Structure

### ISSC Transparent UART Service

The BedJet V2 uses the ISSC Transparent UART service for BLE communication.

**Service UUID**: `49535343-fe7d-4ae5-8fa9-9fafd205e455`

| Characteristic | UUID | Properties | Purpose |
|----------------|------|------------|---------|
| Config | `49535343-6daa-4d02-abf6-19569aca69fe` | read, write | Configuration |
| Bidirectional | `49535343-aca3-481c-91ec-d85e28a60318` | write, notify | Bidirectional data |
| TX (notify) | `49535343-1e4d-4bd9-ba61-23c647249616` | notify | Device → Phone (status) |
| **RX (write)** | `49535343-8841-43f4-a8d4-ecbe34729bb3` | write, write-without-response | Phone → Device (commands) |

---

## Command Protocol

### Command Format

All commands are written to the RX characteristic with **Write Request** (ATT opcode 0x12, response=True).

```
Format: 58 TYPE SUBTYPE PARAM [extra bytes...] CHECKSUM

Byte 0: 0x58 - Command prefix (always)
Byte 1: Command type
Byte 2: Command subtype
Byte 3+: Parameters (varies by command)
Last byte: Checksum
```

### Checksum Calculation

**All commands require a checksum as the final byte.**

```
checksum = 0xFF - (sum of all preceding bytes & 0xFF)
```

**Verification:** `sum(all_bytes_including_checksum) & 0xFF == 0xFF`

**Example (HEAT toggle):**
- Data bytes: `58 02 01 02`
- Sum: 0x58 + 0x02 + 0x01 + 0x02 = 0x5D
- Checksum: 0xFF - 0x5D = 0xA2
- Complete command: `58 02 01 02 a2`

---

### Initialization Command

Sent at connection before other commands. iOS sends this 1-2 times.

```
INIT: 58 01 0b 9b

Bytes: 58 01 0b 9b
       │  │  │  └── Checksum (0xFF - 0x64 = 0x9b)
       │  │  └───── Subtype: 0x0b
       │  └──────── Type: 0x01 (init)
       └─────────── Prefix: 0x58
```

---

### Mode Commands (Toggle)

**Important:** Mode commands are **toggles**, not direct sets. Sending the same command turns the mode ON, sending again turns it OFF.

```
MODE_TOGGLE: 58 02 01 MODE CHECKSUM

MODE values (for toggling):
  0x01 - TURBO
  0x02 - HEAT
  0x03 - COOL
  0x04 - Adjust UP (fan speed or temp depending on mode)
  0x05 - Adjust DOWN (fan speed or temp depending on mode)
```

| Command | Hex Bytes | Checksum | Full Command | Description |
|---------|-----------|----------|--------------|-------------|
| TURBO | `58 02 01 01` | `0xa3` | `58 02 01 01 a3` | Toggle turbo mode |
| HEAT | `58 02 01 02` | `0xa2` | `58 02 01 02 a2` | Toggle heat mode |
| COOL | `58 02 01 03` | `0xa1` | `58 02 01 03 a1` | Toggle cool mode |
| Adjust UP | `58 02 01 04` | `0xa0` | `58 02 01 04 a0` | Increase fan/temp |
| Adjust DOWN | `58 02 01 05` | `0x9f` | `58 02 01 05 9f` | Decrease fan/temp |


### Adjust UP/DOWN Behavior

The UP/DOWN commands (0x04/0x05) control **fan speed** in all modes.

| Current Mode | Adjust UP (0x04) | Adjust DOWN (0x05) | Verified |
|--------------|------------------|-------------------|----------|
| **HEAT** | Fan speed +5% | Fan speed -5% | ✓ |
| **COOL** | Fan speed +5% | Fan speed -5% | ✓ |
| **TURBO** | Fan speed +5% | Fan speed -5% | ✓ |
| **OFF** | No effect | No effect | |

**Note**: The same UP/DOWN button commands (`58 02 01 04/05`) work identically in all active modes. The app also sends direct fan set commands (`58 07 0E ...`) which set the exact fan percentage.

---

### Temperature Command

Set the target temperature in Fahrenheit (HEAT mode).

```
SET_TEMP: 58 02 07 TEMP_BYTE CHECKSUM

Encoding (verified 2026-01-31): temp_byte = (fahrenheit - 32) / 0.9
This is the inverse of STATUS decoding: temp_f = byte × 0.9 + 32

Example: 85°F → (85 - 32) / 0.9 = 58.89 → 59 (0x3b)

Valid range: 72°F - 104°F (app max)
```

| Target °F | Temp Byte | Checksum | Full Command |
|-----------|-----------|----------|--------------|
| 72°F | `0x36` (54) | `0x68` | `58 02 07 36 68` |
| 80°F | `0x3C` (60) | `0x62` | `58 02 07 3c 62` |
| 85°F | `0x40` (64) | `0x5e` | `58 02 07 40 5e` |
| 90°F | `0x44` (68) | `0x5a` | `58 02 07 44 5a` |
| 95°F | `0x47` (71) | `0x57` | `58 02 07 47 57` |
| 100°F | `0x4B` (75) | `0x53` | `58 02 07 4b 53` |
| 104°F | `0x50` (80) | `0x4e` | `58 02 07 50 4e` |


---

### Settings Commands

Control beep and LED settings using a bitmask.

```
SET_SETTINGS: 58 02 11 SETTINGS_BYTE CHECKSUM

Bit 0 (0x01): Beeps OFF
Bit 1 (0x02): LEDs OFF
```

| Setting | Value | Checksum | Full Command | Description |
|---------|-------|----------|--------------|-------------|
| Default | `0x00` | `0x94` | `58 02 11 00 94` | Beeps ON, LEDs ON |
| Silent | `0x01` | `0x93` | `58 02 11 01 93` | Beeps OFF, LEDs ON |
| No LEDs | `0x02` | `0x92` | `58 02 11 02 92` | Beeps ON, LEDs OFF |
| Quiet | `0x03` | `0x91` | `58 02 11 03 91` | Beeps OFF, LEDs OFF |

---

### Timer Command

There are TWO timer command formats:

#### Simple Timer (from button presses)
```
TIMER_BUTTON: 58 03 06 02 10 8C

This appears to cycle through timer presets when pressed repeatedly.
```

#### Extended Timer Command (direct set)
```
SET_TIMER: 58 07 0E [MODE] [STEP] [BYTE5] [HOURS] [MINUTES] 00 [CHECKSUM]

MODE: 0x01=TURBO, 0x02=HEAT, 0x03=COOL
STEP: fan_percent / 5 (1-20)
BYTE5: Target temperature with the high bit set, see below
HOURS: 0x00-0x0C (0-12 hours)
MINUTES: 0x00-0x3B (0-59 minutes)

Timer encoding:
- HOURS and MINUTES are direct (0-12h, 0-59m) in extended commands.
- App often uses minutes when HOURS=0; mixed hours+minutes (e.g., 9h59m) are valid.

**Note:** The target temperature is embedded in BYTE5, so any timer command must include the current target temp.
The CLI reads status first and reuses the current target temp to avoid changing it accidentally.
```

| Timer | HOURS | MINUTES | Example Command (HEAT) |
|-------|-------|---------|------------------------|
| 20 min | `0x00` | `0x14` | `58 07 0E 02 11 CC 00 14 00 9F` |
| 1 hour | `0x01` | `0x00` | `58 07 0E 02 11 CC 01 00 00 B2` |
| 2 hours | `0x02` | `0x00` | `58 07 0E 02 11 CC 02 00 00 B1` |
| 4 hours | `0x04` | `0x00` | `58 07 0E 02 11 B6 04 00 00 C5` |
| 10 hours | `0x0A` | `0x00` | `58 07 0E 02 11 B6 0A 00 00 BF` |

**Note**: Maximum timer is limited by temperature **and fan speed**. See "Auto-Shutoff Max Time" section below.

**BYTE5 Encoding**: This byte is the current target temperature with the high bit set.

```
BYTE5 = temp_byte + 0x80
      = (fahrenheit × 0.75) + 128

Decoding: fahrenheit = (BYTE5 - 128) / 0.75
                     = (BYTE5 - 0x80) × 4/3
```

| Target °F | temp_byte | BYTE5 | BYTE5 Hex |
|-----------|-----------|-------|-----------|
| 60°F | 45 | 173 | `0xAD` |
| 72°F | 54 | 182 | `0xB6` |
| 101°F | 76 | 204 | `0xCC` |


---

### Direct Fan Speed Command (Mode-Specific)

The direct fan speed command differs between TURBO, HEAT, and COOL modes.

**IMPORTANT:** Using the wrong mode's command will switch the device to that mode! Note that the fan UP/DOWN buttons (`58 02 01 04/05`) are mode-agnostic, but setting a specific speed is not. You should read a status packet before setting fan speed so you know which mode it's currently on.

**IMPORTANT**: This command also includes timer bytes! If you don't preserve the current timer, it will be reset. You can also get these from the status packet you used to get current mode. 

**IMPORTANT**: Changing fan speed can impact max run time (based on temp), see Auto-Shutoff Max Time section below and in situations where the new settings should have a lower timer than is currently remaining, it should be set to the new lower value. It was not tested if the unit will handle this for you or if it should be done client side. 

```
SET_FAN: 58 07 0E [MODE] [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]

MODE: 0x01=TURBO, 0x02=HEAT, 0x03=COOL
STEP: Fan speed as step value (step × 5 = percent)
BYTE5: Current target temperature + 0x80 (see BYTE5 formula in Timer section)
HOURS: Timer hours (0x00-0x0C)
MINUTES: Timer minutes (0x00-0x3B)
BYTE8: Additional parameter (varies by mode, purpose unclear)
```

**To preserve timer when changing fan speed:**
1. Read current status to get TimeRemaining
2. Convert to hours/minutes
3. Include those values in the fan command

#### TURBO Mode Fan Command

```
SET_FAN_TURBO: 58 07 0E 01 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
```

| Fan % | Step | Timer | Example Command |
|-------|------|-------|-----------------|
| 90% | `0x12` (18) | 4min | `58 07 0E 01 12 B6 00 04 27 9E` |

#### HEAT Mode Fan Command

```
SET_FAN_HEAT: 58 07 0E 02 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
```

| Fan % | Step | Timer | Example Command |
|-------|------|-------|-----------------|
| 70% | `0x0E` (14) | 19min | `58 07 0E 02 0E B6 00 13 37 82` |
| 75% | `0x0F` (15) | 19min | `58 07 0E 02 0F B6 00 13 33 85` |

#### COOL Mode Fan Command

```
SET_FAN_COOL: 58 07 0E 03 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHECKSUM]
```

| Fan % | Step | Timer | Example Command |
|-------|------|-------|-----------------|
| 25% | `0x05` (5) | 9h59m | `58 07 0E 03 05 CC 09 3B 2D 4D` |
| 60% | `0x0C` (12) | 9h59m | `58 07 0E 03 0C B6 09 3B 37 52` |
| 75% | `0x0F` (15) | 9h59m | `58 07 0E 03 0F CC 09 3B 24 4C` |

**Fan Step Encoding (all modes):**

```
step = fan_percent / 5
fan_percent = step × 5

Examples:
  Step 0x05 =  5 → 25%
  Step 0x0A = 10 → 50%
  Step 0x0C = 12 → 60%
  Step 0x0F = 15 → 75%
  Step 0x12 = 18 → 90%
  Step 0x14 = 20 → 100%
```

---

### Command Summary Table

| Command | Full Hex | Description |
|---------|----------|-------------|
| INIT | `58 01 0b 9b` | Initialize connection |
| TURBO toggle | `58 02 01 01 a3` | Toggle turbo mode |
| HEAT toggle | `58 02 01 02 a2` | Toggle heat mode |
| COOL toggle | `58 02 01 03 a1` | Toggle cool mode |
| Adjust UP | `58 02 01 04 a0` | Increase fan speed |
| Adjust DOWN | `58 02 01 05 9f` | Decrease fan speed |
| SET TEMP | `58 02 07 XX YY` | Set temperature |
| Settings Default | `58 02 11 00 94` | Beeps ON, LEDs ON |
| Settings Silent | `58 02 11 01 93` | Beeps OFF |
| Settings No LEDs | `58 02 11 02 92` | LEDs OFF |
| Settings Quiet | `58 02 11 03 91` | Both OFF |
| TIMER BUTTON | `58 03 06 02 10 8c` | Rotate timer presets |
| SET TIMER (extended) | `58 07 0e [MODE] [STEP] [BYTE5] [HOURS] [MINUTES] 00 [CHK]` | Direct set timer (includes fan + target temp) |
| SET FAN (HEAT) | `58 07 0e 02 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHK]` | Direct fan % (HEAT mode) |
| SET FAN (COOL) | `58 07 0e 03 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHK]` | Direct fan % (COOL mode) |
| SET FAN (TURBO) | `58 07 0e 01 [STEP] [BYTE5] [HOURS] [MINUTES] [BYTE8] [CHK]` | Direct fan % (TURBO mode) |

---

## Status Protocol

### Status Packet Format

The BedJet broadcasts 14-byte status packets approximately every second via BLE notifications on the TX characteristic.

```
Status Packet: 14 bytes

Byte  0: 0x59 - Sync byte (ASCII 'Y')
Byte  1: 0x0b - Packet type/length indicator
Byte  2: 0x02 - Unknown (always 0x02)
Byte  3: Actual air temperature
Byte  4: Fan level (mode-dependent)
Byte  5: Operating mode / timer high byte
Byte  6: Timer low byte
Byte  7: Target temp (low 7 bits) + zone flag (bit7)
Byte  8: Settings flags (bit7 = muted; LED flag is in byte3)
Byte  9-10: Unknown (usually 0x00)
Byte 11: TURBO allowance / used seconds (0-600). Remaining allowance = 600 - byte11.
Byte 12: Unknown (usually 0x00)
Byte 13: Sequence number (incrementing)
```

---

### Mode Detection (Byte 5)

**Byte 5 is overloaded**: it contains mode *or* timer bits depending on state.  
For long timers, byte5 holds hours (high nibble) + minutes (low nibble), so values like
`0x00–0x04` and `0x05/0x09/0x0A` can appear even when the device is NOT in OFF/HEAT/TRANSITIONING.

**Reliable discriminator is byte4**:
- COOL mode: byte4 = 97-116 (fan encoding with offset 96)
- HEAT mode: byte4 = 65-84 (fan encoding with offset 64)
- TURBO mode: byte4 = 0x21-0x34 (fan encoding with offset 0x20)

Turbo detection (fallback):
- byte5 in 0x01–0x04 **and** byte4 is outside HEAT/COOL/TURBO fan ranges → TURBO (timer nibble collision)

**Note**: byte5 can be `0x00` in active modes when hours=0 and the Q6 minute high nibble is 0. Do not treat `byte5==0x00` as OFF unless byte4 is outside all fan-encoding ranges.

```python
def detect_mode(byte4, byte5):
    is_cool = 97 <= byte4 <= 116
    is_heat = 65 <= byte4 <= 84
    is_turbo_fan = 0x21 <= byte4 <= 0x34

    if is_cool:
        return "COOL"
    if is_heat:
        return "HEAT"
    if is_turbo_fan:
        return "TURBO"

    if byte5 in (0x01, 0x02, 0x03, 0x04):
        return "TURBO"

    if byte5 in (0x05, 0x09, 0x0a):
        return "TRANSITIONING"
    if byte5 == 0x00:
        return "OFF"

    return "UNKNOWN"
```

**Examples:**
- `byte4=0x32`, `byte5=0x00` → **TURBO** (fan 90% via byte4; byte5 is timer nibble)
- `byte4=0x6E`, `byte5=0x03` → **COOL** (fan 50% via byte4; byte5 looks like HEAT state but is timer data)
- `byte4=0x14`, `byte5=0x00` → **OFF** (no fan encoding; byte5=0x00)

---

### Status Byte Details

#### Byte 3: Actual Air Temperature + LED Flag

**IMPORTANT**: Byte 3 contains BOTH temperature AND LED status!

```
Bit 7 (0x80): LED status flag
  0 = LEDs are ON
  1 = LEDs are OFF

Bits 0-6: Actual temperature value
```

**Parsing:**
```python
led_off = (byte3 & 0x80) != 0
actual_temp_raw = byte3 & 0x7F  # mask off LED bit
actual_temp_f = actual_temp_raw * 0.9 + 32
```

**Examples:**
- `0x34` (52) = LED ON, temp raw = 52 → 78.8°F
- `0xB4` (180) = LED OFF, temp raw = 52 → 78.8°F


#### Byte 4: Fan Level (Mode-Dependent)
Fan speed is always in 5% increments (5% minimum, 100% maximum).

**COOL Mode:**
```
fan_percent = (byte4 - 96) × 5

Example: byte4 = 108 → (108 - 96) × 5 = 60%
Valid range: byte4 97-116 → 5-100%
```

**HEAT Mode (verified 2026-01-31):**
```
fan_percent = (byte4 - 64) × 5

Example: byte4 = 79 (0x4F) → (79 - 64) × 5 = 75%
Valid range: byte4 65-84 → 5-100%
```

Note: Target temp is in byte 7, NOT byte 4!

**TURBO Mode:**
```
fan_percent = (byte4 - 0x20) × 5

Example: byte4 = 0x32 → (0x32 - 0x20) × 5 = 90%
Valid range: byte4 0x21-0x34 → 5-100%
```
Target temp is not reported in TURBO status; app displays 109°F. Byte7 often retains the last HEAT target (low 7 bits) plus zone flag.
Turbo allowance: byte11 counts turbo-used seconds (0-600). Remaining = 600 - byte11.

#### Byte 5: Mode / Timer High Byte

See Mode Detection section above. When using long timers (COOL/HEAT/TURBO), byte 5 carries:
- High nibble: hours (0-12)
- Low nibble: high 4 bits of minutes × 64 (Q6 minutes)
Note: 12h timers yield byte5 >= `0xC0`, so byte5 is not constrained to `0x90-0xAF`.

#### Byte 6: Timer Low Byte

Timer value depends on mode:
- Long timer (COOL/HEAT/TURBO): combine with byte5 as Q6 minutes (see Timer Parsing)

#### Byte 7: Target Temperature (HEAT Mode) + Zone Flag

**HEAT Mode:**
```
target_temp_f = (byte7 & 0x7F) × 0.9 + 32
zone_high = (byte7 & 0x80) != 0

Example: byte7 = 54 (0x36) → 54 × 0.9 + 32 = 80.6°F
```

In other modes, value varies and often retains the last HEAT target temp in the low 7 bits (e.g., OFF mode frequently shows `0x41` → 90.5°F).
Zone flag (bit7) appears to toggle with the dual-zone physical switch.
In TURBO mode, app displays 109°F but byte7 does not carry that value.

#### Byte 8: Settings Flags (Mute)

| Bit | Mask | Meaning | 0 | 1 |
|-----|------|---------|---|---|
| 7 | `0x80` | Sounds muted | Sounds ON | Muted |

**Parsing:**
```python
muted = (byte8 & 0x80) != 0
```

Other bits are currently unknown; no other bit changes observed in captures.


**LED Status:** Located in **Byte 3 bit 7** (see Byte 3 section above), NOT in byte 8.

#### Byte 13: Sequence Number

Incrementing counter (0-255) for packet ordering.

---

### Timer Parsing

Timer encoding varies by mode:

**Long Timer (COOL / HEAT long / TURBO):**
```
hours = byte5 >> 4
sub_raw = ((byte5 & 0x0F) << 8) | byte6      # minutes * 64 (Q6 minutes)
timer_seconds = hours * 3600 + (sub_raw * 60 + 32) // 64

Example: byte5=0x9e, byte6=0xf4
  hours=9, sub_raw=0xEF4=3828
  timer ≈ 9h59m49s
```

Helper:
```python
def decode_long_timer_seconds(byte5, byte6):
    hours = byte5 >> 4
    sub_raw = ((byte5 & 0x0F) << 8) | byte6
    return hours * 3600 + (sub_raw * 60 + 32) // 64
```

**Note:** byte5 contains timer bits in long-timer modes, so values like 0x02-0x04 can appear even when not in HEAT mode. Use byte4 fan ranges to decide mode.

**TURBO Mode:**
- Uses the same long-timer encoding (bytes 5-6) as above.
- Target temperature is not reported in status; app displays 109°F and byte7 typically retains last HEAT target + zone flag.
- App only allows 5m or 10m timers (10m max). See Turbo Allowance section -- if out of allowance, the bedjet will switch to heat mode.

---

### Auto-Shutoff Max Time (HEAT Mode)

The app enforces max runtime based on **target temperature and fan speed**. 

**IMPORTANT:** It has not been tested if the bedjet unit enforces these if you violate them, so be safe and enforce them client side.

Max target temperature in the app is **104°F**.

Summary (HEAT):
- ≤92°F: 12h at all fan speeds
- 93°F: 10-70% → 12h, 80-100% → 4h
- 94°F: 10-60% → 12h, 70-100% → 4h
- 95-96°F: 10-50% → 12h, 60-100% → 4h
- 97-98°F: 10-20% → 12h, 30-40% → 6h, 50-100% → 4h
- 99-100°F: 10-30% → 6h, 40-50% → 4h, 60-100% → 2h
- 101°F: 10-20% → 6h, 30% → 4h, 40-50% → 2h, 60-100% → 1h
- 102-103°F: 10-20% → 6h, 30% → 4h, 40% → 2h, 50-100% → 1h
- 104°F: 10-20% → 4h, 30-40% → 2h, 50-100% → 1h

Full table (HEAT):

| Temp (°F) | 10% | 20% | 30% | 40% | 50% | 60% | 70% | 80% | 90% | 100% |
|-----------|-----|-----|-----|-----|-----|-----|-----|-----|-----|------|
| 92 | 12h | 12h | 12h | 12h | 12h | 12h | 12h | 12h | 12h | 12h |
| 93 | 12h | 12h | 12h | 12h | 12h | 12h | 12h | 4h  | 4h  | 4h  |
| 94 | 12h | 12h | 12h | 12h | 12h | 12h | 4h  | 4h  | 4h  | 4h  |
| 95 | 12h | 12h | 12h | 12h | 12h | 4h  | 4h  | 4h  | 4h  | 4h  |
| 96 | 12h | 12h | 12h | 12h | 12h | 4h  | 4h  | 4h  | 4h  | 4h  |
| 97 | 12h | 12h | 6h  | 6h  | 4h  | 4h  | 4h  | 4h  | 4h  | 4h  |
| 98 | 12h | 12h | 6h  | 6h  | 4h  | 4h  | 4h  | 4h  | 4h  | 4h  |
| 99 | 6h  | 6h  | 6h  | 4h  | 4h  | 2h  | 2h  | 2h  | 2h  | 2h  |
| 100 | 6h  | 6h  | 6h  | 4h  | 4h  | 2h  | 2h  | 2h  | 2h  | 2h  |
| 101 | 6h  | 6h  | 4h  | 2h  | 2h  | 1h  | 1h  | 1h  | 1h  | 1h  |
| 102 | 6h  | 6h  | 4h  | 2h  | 1h  | 1h  | 1h  | 1h  | 1h  | 1h  |
| 103 | 6h  | 6h  | 4h  | 2h  | 1h  | 1h  | 1h  | 1h  | 1h  | 1h  |
| 104 | 4h  | 4h  | 2h  | 2h  | 1h  | 1h  | 1h  | 1h  | 1h  | 1h  |

No simple linear formula fits the table; the app appears to use a discrete lookup table.

### Example Status Packets

**OFF Mode:**
```
59 0b 02 a7 0c 00 00 41 00 00 00 00 00 a5
         │  │  │  │  │              └── Sequence: 0xa5
         │  │  │  │  └───────────────── Flags: 0x00
         │  │  │  └──────────────────── Target temp (byte7=0x41 → 90.5°F), zone=Low
         │  │  └─────────────────────── Timer: 0x00 (off)
         │  └────────────────────────── Mode: 0x00 (OFF)
         └───────────────────────────── Temp: 0xa7 → (0x27)*0.9+32=67.1°F (LED off)
```

---

---

## Formula Summary


| Field | Formula | Notes |
|-------|---------|-------|
| Air temp (byte3) | `(byte3 & 0x7F) * 0.9 + 32` | Bit 7 is LED flag |
| Target temp (HEAT) | `(byte7 & 0x7F) * 0.9 + 32` | byte7 range varies by temp |
| Zone flag | `byte7 & 0x80` | 1=High, 0=Low |
| Fan % (COOL) | `(byte4 - 96) * 5` | byte4 range 97-116 |
| Fan % (HEAT) | `(byte4 - 64) * 5` | byte4 range 65-84 |
| Fan % (TURBO) | `(byte4 - 0x20) * 5` | byte4 range 0x21-0x34 |
| Timer (COOL/HEAT/TURBO) | Q6 minutes | `hours=byte5>>4; sub_raw=((byte5&0x0F)<<8)|byte6; seconds=hours*3600+(sub_raw*60+32)/64` |
| Turbo allowance remaining | seconds | `max(0, 600 - byte11)` |
| LED flag | `byte3 bit 7` | 0=ON, 1=OFF |
| Mute flag | `byte8 bit 7` | 0=sounds ON, 1=muted |

---

## Comparison: BedJet V3 vs V2

| Feature | V3 | V2 |
|---------|----|----|
| BLE Service | Custom (`bed0-...`) | ISSC Transparent UART |
| Service UUID | `00001000-bed0-0080-aa55-4265644a6574` | `49535343-fe7d-4ae5-8fa9-9fafd205e455` |
| Command Prefix | `0x01` | `0x58` |
| Command Format | `01 XX YY` | `58 XX YY ZZ ... CHECKSUM` |
| Status Packet Size | 20 bytes | 14 bytes |
| Status Prefix | `59 0b 02` | `59 0b 02` (same) |
| Temperature Encoding | Celsius × 2 | Mode-dependent |
| Checksum | None | Required |
| Mode Commands | Direct set | Toggle |

Most of the formulas are different between V2 and V3
