# BedJet CLI

A command-line tool for controlling BedJet V2 devices via Bluetooth LE.

## Overview

Control BedJet V2 devices over Bluetooth LE. Supports Linux (BlueZ) and macOS via `tinygo-org/bluetooth`.

## Installation

### Prerequisites

- Go 1.21 or later
- For Linux: BlueZ 5.x with development headers (`libbluetooth-dev`)
- For macOS: Xcode Command Line Tools

### Building

```bash
cd bedjet-cli
make build
```

```bash
# Build and run
make run
```

## Usage

The CLI caches the last working device address in `~/.bedjet_id`.  
You can usually skip `scan` and `-a` once it’s cached. Use `clear-cache` to force a rescan.

### Scan for BedJet Devices

```bash
# Scan for 10 seconds (default)
bin/bedjet-cli scan

# Scan for 30 seconds
bin/bedjet-cli scan -t 30

# With verbose debug output
bin/bedjet-cli -v scan
```

### Test Connection

```bash
bin/bedjet-cli connect -v
```

### Get Status

```bash
bin/bedjet-cli status
```

```bash
# Watch status updates
bin/bedjet-cli status --watch
```

### Control Modes

```bash
# Turn off (toggles current mode)
bin/bedjet-cli off

# Set to COOL mode
bin/bedjet-cli cool

# Set to HEAT mode
bin/bedjet-cli heat

# Set to TURBO mode
bin/bedjet-cli turbo
```

### Set Temperature

```bash
# Set temperature (72-104 degrees F)
bin/bedjet-cli set-temp 72
```

### Set Fan Speed

```bash
# Set fan to 70% (must be multiple of 5)
bin/bedjet-cli set-fan 70

# Increase/decrease fan by 5%
bin/bedjet-cli fan-up
bin/bedjet-cli fan-down
```

### Set Timer

```bash
# 20 minutes
bin/bedjet-cli set-timer 20

# 1 hour 30 minutes
bin/bedjet-cli set-timer 1:30
```

### Mute / LEDs

```bash
bin/bedjet-cli mute on
bin/bedjet-cli mute off
bin/bedjet-cli led on
bin/bedjet-cli led off
```

## Commands

| Command | Description |
|---------|-------------|
| `scan` | Scan for nearby BedJet devices |
| `connect` | Test connection and discover services |
| `status` | Get current BedJet status |
| `off` | Turn BedJet off |
| `cool` | Set COOL mode |
| `heat` | Set HEAT mode |
| `turbo` | Set TURBO mode |
| `set-temp` | Set target temperature (72-104F) |
| `fan-up` | Increase fan speed by 5% |
| `fan-down` | Decrease fan speed by 5% |
| `set-fan` | Set fan speed (5-100%, 5% steps) |
| `set-timer` | Set auto-shutoff timer |
| `mute` | Toggle sound (subcommands: on/off) |
| `led` | Toggle LEDs (subcommands: on/off) |
| `clear-cache` | Clear cached device address |

## Global Flags

| Flag | Short | Description |
|------|-------|-------------|
| `--address` | `-a` | BedJet MAC address (optional; cached automatically) |
| `--verbose` | `-v` | Enable verbose debug output |

## Troubleshooting

### No devices found during scan

- Ensure BedJet is powered on and not connected to another device
- Check Bluetooth is enabled on your computer
- Try moving closer to the BedJet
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

## License

MIT License
