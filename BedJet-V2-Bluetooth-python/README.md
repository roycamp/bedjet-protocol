# BedJet V2 Bluetooth Control Tool (Python)

A command-line tool for controlling BedJet V2 devices via Bluetooth LE using Python.

## Requirements

- **OS**: macOS or Linux
- **Python**: 3.8+
- **Hardware**: BedJet V2 device within Bluetooth range

## Installation

```bash
# Create virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install bleak
```

## Usage

```bash
python bedjet_v2_control.py <command> [options]
```

### Scan for Devices

```bash
# Scan for BedJet devices (10 second timeout)
python bedjet_v2_control.py scan

# Scan with custom timeout
python bedjet_v2_control.py scan -t 30
```

### Monitor Status

```bash
# Watch status updates (Ctrl+C to stop)
python bedjet_v2_control.py status
```

### Control Modes

```bash
# Toggle heat mode
python bedjet_v2_control.py heat

# Toggle cool mode
python bedjet_v2_control.py cool

# Toggle turbo mode
python bedjet_v2_control.py turbo

# Turn off (toggles current mode off)
python bedjet_v2_control.py off
```

### Set Temperature

```bash
# Set temperature (72-104°F, HEAT mode only)
python bedjet_v2_control.py temp 90
```

### Adjust Fan Speed

```bash
# Increase fan by 5%
python bedjet_v2_control.py fan up

# Decrease fan by 5%
python bedjet_v2_control.py fan down

# Set fan to specific percentage (5-100%, 5% steps)
python bedjet_v2_control.py fan 75
```

### Set Timer

```bash
# Set timer in minutes
python bedjet_v2_control.py timer 90

# Set timer as hours:minutes
python bedjet_v2_control.py timer 1:30

# Set timer as hours minutes
python bedjet_v2_control.py timer 1 30
```

### Control Settings

```bash
# Disable beeps (silent mode)
python bedjet_v2_control.py settings beeps

# Disable LEDs
python bedjet_v2_control.py settings leds

# Disable both beeps and LEDs
python bedjet_v2_control.py settings both

# Restore defaults (beeps and LEDs on)
python bedjet_v2_control.py settings defaults
```

### Send Raw Commands

```bash
# Send raw hex command (auto-adds checksum if 4 bytes)
python bedjet_v2_control.py raw "58 02 01 02"
```

### Debug Mode

```bash
# Show raw status packets with decoded fields
python bedjet_v2_control.py debug
```

### Test Checksums

```bash
# Verify protocol checksum calculations
python bedjet_v2_control.py test
```

## Commands

| Command | Description |
|---------|-------------|
| `scan` | Scan for nearby BedJet devices |
| `status` | Monitor device status continuously |
| `heat` | Toggle HEAT mode |
| `cool` | Toggle COOL mode |
| `turbo` | Toggle TURBO mode |
| `off` | Turn off the device |
| `temp` | Set target temperature (72-104°F) |
| `fan` | Adjust fan speed (up/down/percentage) |
| `timer` | Set auto-shutoff timer |
| `settings` | Control beeps and LEDs |
| `raw` | Send raw hex command |
| `debug` | Debug mode with raw packet display |
| `test` | Test protocol checksum calculations |

## Options

| Option | Short | Description |
|--------|-------|-------------|
| `--address` | `-a` | BedJet Bluetooth address (auto-discovers if not specified) |

## Troubleshooting

### No devices found during scan

- Ensure BedJet is powered on and not connected to another device (phone app, etc.)
- Check Bluetooth is enabled on your computer
- Try moving closer to the BedJet unit
- On Linux, ensure bluetoothd is running: `sudo systemctl status bluetooth`

### Permission denied on Linux

Run with sudo or add your user to the bluetooth group:
```bash
sudo usermod -a -G bluetooth $USER
# Log out and back in
```

### Connection fails on macOS

- Go to System Preferences > Security & Privacy > Privacy > Bluetooth
- Add Terminal (or your terminal app) to the allowed applications

### "bleak library is required" error

Install the bleak library:
```bash
pip install bleak
```

## Protocol Documentation

See [BEDJET_V2_BLUETOOTH_PROTOCOL.md](../BEDJET_V2_BLUETOOTH_PROTOCOL.md) for technical BLE protocol details.

## License

MIT License
