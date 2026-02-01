# BedJet V2 433 MHz RF Protocol

Technical documentation for the BedJet V2 remote control RF protocol.

## Overview

- **FCC ID**: 2ADQC-6002REMC
- **Frequency**: 433.92 MHz
- **Modulation**: OOK (On-Off Keying)

## Packet Format

Each transmission consists of 5 bytes:

| Byte | Field | Description |
|------|-------|-------------|
| 0 | Command | Command code (bit 7 = long press) |
| 1 | Pairing Code 1 | Remote-specific identifier |
| 2 | Pairing Code 2 | Remote-specific identifier |
| 3 | Random | Non-zero value, changes per button press |
| 4 | Checksum | Sum of bytes 0-3 (mod 256) |

## Command Codes

| Code | Hex | Command |
|------|-----|---------|
| 1 | 0x01 | Turbo heat |
| 2 | 0x02 | Normal heat |
| 3 | 0x03 | Cool |
| 4 | 0x04 | Fan speed up |
| 5 | 0x05 | Fan speed down |
| 6 | 0x06 | Mute beep (toggle) |
| 7 | 0x07 | Extend time |

Setting bit 7 (0x80) indicates long press. Example: `0x83` = Cool with long press (used for pairing).

## Signal Timing

### Captured Values (RTL-SDR)

Captured from real BedJet remote using RTL-SDR with rtl_433:

#### Preamble
- ~4000µs OFF
- ~328µs ON
- ~600µs OFF

#### Data Bits (MSB first)
Each bit consists of a fixed ON pulse followed by a variable OFF gap:

| Bit Value | ON Pulse | OFF Gap | Total |
|-----------|----------|---------|-------|
| 0 | 568µs | 456µs | 1024µs |
| 1 | 568µs | 1224µs | 1792µs |

#### End of Frame
- 568µs ON pulse after the last bit

#### Inter-Packet Gap
- ~4816µs between packets when holding a button

### Original Documented Values

These were the originally documented timing values (slightly different from captured):

#### Preamble
- 4000µs OFF
- 400µs ON
- 600µs OFF

#### Data Bits
| Bit Value | ON Pulse | OFF Gap | Total |
|-----------|----------|---------|-------|
| 0 | 600µs | 400µs | 1000µs |
| 1 | 600µs | 1200µs | 1800µs |

## YardStick One Transmission

### Working Baud Rates

Both baud rates have been tested and work for sending commands:

#### 4800 Baud (~208µs per bit)
- Original working configuration
- Timing approximations:
  - Preamble ON: 2 bits = 416µs
  - Data pulse: 3 bits = 624µs
  - Bit 0 gap: 2 bits = 416µs
  - Bit 1 gap: 6 bits = 1248µs

#### 10000 Baud (100µs per bit)
- Higher resolution timing, closer to captured values
- Timing approximations:
  - Preamble ON: 3 bits = 300µs
  - Data pulse: 6 bits = 600µs
  - Bit 0 gap: 5 bits = 500µs
  - Bit 1 gap: 12 bits = 1200µs

### Transmission Notes

- Send at least 5 complete frames per command (10 recommended for reliability)
- First 1-2 frames may be lost while receiver AGC stabilizes
- Random byte must be non-zero and same for all frames of one button press
- Pairing codes must be non-zero
- Gap between packets: ~5ms when simulating held button, 150ms for discrete commands

## Checksum Calculation

```
checksum = (command + pairing1 + pairing2 + random) & 0xFF
```

## Detecting Existing Remote Codes

Use RTL-SDR with rtl_433 to capture existing remote pairing codes:

```bash
rtl_433 -f 433920000 -X 'n=BedJet,m=OOK_PPM,s=456,l=1224,r=4832,g=2000,t=150,bits>=40'
```

Key parameters:
- `OOK_PPM`: Pulse Position Modulation (decodes based on gap width)
- `s=456`: Short gap (bit 0)
- `l=1224`: Long gap (bit 1)
- `r=4832`: Reset/inter-packet gap
- `bits>=40`: Minimum 40 bits (5 bytes)

Example output:
```
model     : BedJet
codes     : {40}064b1e31a0
```

Decoded: cmd=0x06, pair1=0x4B, pair2=0x1E, rand=0x31, chksum=0xA0

## Pairing Process

### Expected Process (from BedJet documentation)

1. Unplug BedJet from wall power for 10-30 seconds
2. Start sending COOL + long press (0x83) command continuously
3. Plug in BedJet and turn it ON
4. BedJet should beep to confirm pairing
5. The BedJet learns the pairing codes from the transmitted signal

### Known Issues

**⚠️ PAIRING NOT WORKING WITH YARDSTICK ONE**

As of testing (January 2026), pairing with YardStick One does not work reliably:

- Sending commands to an already-paired BedJet works correctly
- The pairing process (sending 0x83 during power-on) does not cause the BedJet to learn new codes
- The real physical remote CAN pair successfully using the same process
- Tested with both 4800 and 10000 baud rates
- Tested with various inter-packet gaps (5ms, 50ms, 150ms)
- Timing was matched to captured real remote values

**Possible causes (unconfirmed):**
- BedJet may require exact timing tolerances during pairing that YardStick doesn't achieve
- Pairing may require signal characteristics not captured in timing analysis
- BedJet may only accept pairing from the original remote hardware

**Workaround:**
If you have an existing BedJet remote and an RTL-SDR, capture the existing pairing codes using `detect_remote.py` and use those with `bedjet_control.py`.

## Files

| File | Description | Status |
|------|-------------|--------|
| `bedjet_control.py` | Send commands to BedJet | ✅ Working |
| `bedjet_pair.py` | Pair YardStick with BedJet | ❌ Not working |
| `detect_remote.py` | Detect existing remote codes (RTL-SDR) | ✅ Working |
| `capture_signal.py` | Raw signal capture for debugging | ✅ Working |
