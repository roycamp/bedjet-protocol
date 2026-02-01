# BedJet RF Remote Control

Control your BedJet using a YardStick One USB transceiver.

## Requirements

- **Hardware**: [YardStick One](https://greatscottgadgets.com/yardstickone/)
- **Hardware (for setup)**: [RTL-SDR](https://www.rtl-sdr.com/) receiver (to capture existing remote codes)
- **OS**: macOS or Linux
- **Python**: 3.8+

## Installation

```bash

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install rfcat

# For RTL-SDR detection (optional, for setup only)
brew install rtl_433  # macOS
# apt install rtl-433  # Linux
```

## Setup

### Option 1: Capture Existing Remote Codes (Recommended)

If you have the original BedJet remote and an RTL-SDR receiver:

```bash
python detect_remote.py
```

Press any button on your remote. The script will display your pairing codes:

```
DETECTED REMOTE!
  Pairing Code 1: 0x4B (75)
  Pairing Code 2: 0x1E (30)
```

The codes are automatically saved to `~/.bedjet_433mhz_id`.

### Option 2: Direct Pairing (⚠️ NOT WORKING)

> **Warning:** Direct pairing with YardStick One is not currently working. See [Known Issues](#known-issues).

```bash
python bedjet_pair.py
```

## Sending Commands

Once you have pairing codes configured:

```bash
python bedjet_control.py <command>
```

## Commands

| Command | Description |
|---------|-------------|
| `heat` | Normal heat mode |
| `turbo` | Turbo heat mode |
| `cool` | Cool mode |
| `fan_up` | Increase fan speed |
| `fan_down` | Decrease fan speed |
| `mute` | Toggle beep mute |
| `extend` | Extend time |

## Examples

```bash
# Turn on heat
python bedjet_control.py heat

# Turn on cool mode
python bedjet_control.py cool

# Toggle mute
python bedjet_control.py mute

# Increase fan speed
python bedjet_control.py fan_up

# List all commands
python bedjet_control.py --list
```

## Options

```
python bedjet_control.py <command> [options]

Options:
  --repeat N    Number of transmissions (default: 10)
  --freq F      Frequency in MHz (default: 433.92)
  --long        Send as long press
  --test        Show packet without transmitting
  --list        List available commands
```

## Known Issues

### Pairing Does Not Work

Direct pairing (bedjet_pair.py) with YardStick One (programming the BedJet with new codes) does not work reliably. The physical remote can pair successfully, but the YardStick transmission is not accepted during the pairing window. Needs additional debugging.

**Tested configurations that did not work:**
- 4800 baud and 10000 baud rates
- Various inter-packet gaps (5ms, 50ms, 150ms)
- Timing matched to captured real remote values

**Workaround:** Use an RTL-SDR to capture your existing remote's pairing codes with `detect_remote.py`.

### macOS Crash on Exit

This is a known libusb issue on macOS. The command still works - ignore the crash message.

## Troubleshooting

**Command doesn't work reliably:**
- Increase repeats: `--repeat 15`
- Make sure YardStick One antenna is attached
- Move closer to the BedJet unit

**"No Dongle Found" error:**
- Reconnect YardStick One USB
- Try a different USB port

**detect_remote.py doesn't detect signals:**
- Make sure RTL-SDR is connected (not YardStick)
- Check rtl_433 is installed: `brew install rtl_433`
- Try running `python capture_signal.py` for raw signal analysis

## Protocol Documentation

See [BEDJET_V2_REMOTE_433MHZ_PROTOCOL.md](../BEDJET_V2_REMOTE_433MHZ_PROTOCOL.md) for technical RF protocol details including:
- Packet format and checksum
- Signal timing (captured and documented values)
- YardStick One baud rate configurations
- rtl_433 flex decoder settings

## Files

| File | Description | Status |
|------|-------------|--------|
| `bedjet_control.py` | Send commands to BedJet | ✅ Working |
| `bedjet_pair.py` | Pair YardStick with BedJet | ❌ Not working |
| `detect_remote.py` | Detect existing remote codes (RTL-SDR) | ✅ Needs testing |
| `capture_signal.py` | Raw signal capture for debugging | ✅ Working |
| `BEDJET_V2_REMOTE_433MHZ_PROTOCOL.md` | Protocol documentation | |

## How It Works

The BedJet uses 433 MHz OOK (On-Off Keying) radio signals. Each remote has unique pairing codes that identify it to the BedJet unit.

This tool captures the pairing codes from your existing remote using an RTL-SDR receiver, then uses those codes with a YardStick One to send commands.

The YardStick One transmits properly-formatted RF packets that the BedJet recognizes and responds to. The YardStick One is not able to capture the physical remote correctly meaning it cannot detect the pairing code it should be using. If you have an RTL-SDR you can use that to detect your existing remote.  Alternatively, you could pair a new virtual remote (bedjet_pair.py) but this is not working yet. 
