#!/usr/bin/env python3
"""
BedJet Remote Pairing Tool

Pairs your BedJet with this controller by sending pairing signals.
No need to capture existing remote codes - we program the BedJet with new codes.

Requirements:
    - YardStick One USB transceiver

Usage:
    python bedjet_pair.py
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

CONFIG_FILE = Path.home() / ".bedjet_433mhz_id"
FREQUENCY = 433920000  # 433.92 MHz

# Default pairing codes - can be any non-zero values
DEFAULT_PAIR1 = 0x4B
DEFAULT_PAIR2 = 0x1E

# BedJet command codes
COMMANDS = {
    "turbo": 0x01,
    "heat": 0x02,
    "cool": 0x03,
    "fan_up": 0x04,
    "fan_down": 0x05,
    "mute": 0x06,
    "extend": 0x07,
}


def load_config(config_file: Path = CONFIG_FILE) -> dict:
    """Load pairing codes from config file."""
    if not config_file.exists():
        return None
    with open(config_file, 'r') as f:
        return json.load(f)


def save_config(pairing_code_1: int, pairing_code_2: int, config_file: Path = CONFIG_FILE):
    """Save pairing codes to config file."""
    config = {
        "pairing_code_1": pairing_code_1,
        "pairing_code_2": pairing_code_2,
        "frequency_hz": FREQUENCY,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(config_file, 'w') as f:
        json.dump(config, f, indent=2)
    print(f"\nConfiguration saved to: {config_file}")


def build_packet(command: int, pair1: int, pair2: int, random_byte: int = None) -> bytes:
    """Build a BedJet RF packet."""
    if random_byte is None:
        random_byte = random.randint(1, 255)
    checksum = (command + pair1 + pair2 + random_byte) & 0xFF
    return bytes([command, pair1, pair2, random_byte, checksum])


class YardStickTransmitter:
    """YardStick One transmitter using rfcat."""

    # Use 10000 baud (100µs per bit) for finer timing control
    # This allows us to match the real remote timing more closely
    BAUD_RATE = 10000  # 100us per bit

    def __init__(self, freq_hz: int = FREQUENCY):
        self.device = None
        self.freq_hz = freq_hz

    def open(self) -> bool:
        """Open connection to YardStick One."""
        try:
            from rflib import RfCat, MOD_ASK_OOK

            self.device = RfCat()
            self.device.setFreq(self.freq_hz)
            self.device.setMdmModulation(MOD_ASK_OOK)
            self.device.setMdmDRate(self.BAUD_RATE)
            self.device.setMdmSyncMode(0)
            self.device.setMaxPower()
            self.device.setEnablePktCRC(False)
            self.device.setEnablePktDataWhitening(False)
            self.device.makePktFLEN(255)

            return True

        except ImportError:
            print("Error: rfcat library not installed")
            print("Install with: pip install rfcat")
            return False
        except Exception as e:
            print(f"Error opening YardStick One: {e}")
            return False

    def close(self):
        """Close connection."""
        if self.device:
            try:
                self.device.setModeIDLE()
            except:
                pass
            try:
                self.device.cleanup()
            except:
                pass
            self.device = None

    def transmit_packet(self, packet: bytes) -> bool:
        """Transmit a BedJet packet with proper OOK encoding."""
        if not self.device:
            return False

        ook_data = self._build_ook_stream(packet)

        try:
            self.device.RFxmit(ook_data)
            return True
        except Exception as e:
            print(f"Transmit error: {e}")
            return False

    def _build_ook_stream(self, packet: bytes) -> bytes:
        """
        Build raw OOK bit stream for BedJet packet.

        At 10000 baud (100µs per bit), timing from captured real remote:
        - Preamble OFF: 4000µs = 40 bits
        - Preamble ON: 328µs = 3 bits (300µs)
        - Preamble gap: 600µs = 6 bits
        - Data pulse: 568µs = 6 bits (600µs)
        - Bit 0 gap: 456µs = 5 bits (500µs)
        - Bit 1 gap: 1224µs = 12 bits (1200µs)
        """
        bits = []

        # Preamble: 4ms off, ~330us on, ~600us off (matching captured timing)
        bits.extend([0] * 40)   # 4000us off
        bits.extend([1] * 3)    # 300us on (real: 328us)
        bits.extend([0] * 6)    # 600us off

        # Data bytes (MSB first)
        for byte in packet:
            for bit_pos in range(7, -1, -1):
                data_bit = (byte >> bit_pos) & 1
                # 568us pulse = 6 bits (600us)
                bits.extend([1] * 6)
                # Gap depends on bit value
                if data_bit == 0:
                    bits.extend([0] * 5)   # 456us gap = 5 bits (500us)
                else:
                    bits.extend([0] * 12)  # 1224us gap = 12 bits (1200us)

        # End pulse and trailing off
        bits.extend([1] * 6)   # Final pulse
        bits.extend([0] * 48)  # ~4.8ms trailing off (matches inter-packet gap)

        # Convert bits to bytes
        data = []
        for i in range(0, len(bits), 8):
            byte_bits = bits[i:i+8]
            while len(byte_bits) < 8:
                byte_bits.append(0)
            byte_val = 0
            for j, b in enumerate(byte_bits):
                if b:
                    byte_val |= (1 << (7 - j))
            data.append(byte_val)

        return bytes(data)


def send_pairing_signal(pair1: int, pair2: int, duration: int = 20):
    """Send continuous pairing signals for the specified duration."""

    print(f"\nConnecting to YardStick One...")

    tx = YardStickTransmitter()
    if not tx.open():
        return False

    try:
        # Use COOL command with long press flag (0x83) - protocol says this is for pairing
        cmd = COMMANDS["cool"] | 0x80  # 0x83

        print(f"Frequency: {FREQUENCY / 1e6:.2f} MHz")
        print(f"Pairing codes: 0x{pair1:02X}, 0x{pair2:02X}")
        print(f"Command: 0x{cmd:02X} (cool + long press)")
        print(f"\nSending pairing signal for {duration} seconds...")
        print("=" * 50)

        start = time.time()
        count = 0
        random_byte = random.randint(1, 255)  # Same random for all packets (simulates held button)

        while time.time() - start < duration:
            packet = build_packet(cmd, pair1, pair2, random_byte)

            if not tx.transmit_packet(packet):
                print("Transmit failed!")
                return False

            count += 1
            elapsed = time.time() - start
            remaining = duration - elapsed

            if count % 20 == 0:
                sys.stdout.write(f"\r  Transmitted {count} packets... ({remaining:.0f}s remaining)  ")
                sys.stdout.flush()

            # Minimal gap - the 4.8ms trailing off is now built into the packet
            time.sleep(0.001)

        print(f"\r  Transmitted {count} packets... (done!)                    ")
        print("=" * 50)
        print(f"Sent {count} pairing packets in {duration} seconds.")
        return True

    finally:
        time.sleep(0.2)
        tx.close()


def main():
    parser = argparse.ArgumentParser(
        description="BedJet Pairing Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Pairing Process:
  1. Unplug your BedJet for 10-30 seconds
  2. Run this script
  3. Plug in the BedJet and turn it ON
  4. The script will send pairing signals
  5. BedJet should beep to confirm pairing

After pairing, use bedjet_control.py to send commands.
        """
    )
    parser.add_argument("--pair1", type=lambda x: int(x, 0), default=DEFAULT_PAIR1,
                        help=f"Pairing code 1 (default: 0x{DEFAULT_PAIR1:02X})")
    parser.add_argument("--pair2", type=lambda x: int(x, 0), default=DEFAULT_PAIR2,
                        help=f"Pairing code 2 (default: 0x{DEFAULT_PAIR2:02X})")
    parser.add_argument("--duration", "-t", type=int, default=20,
                        help="Duration to send pairing signal (default: 20 seconds)")

    args = parser.parse_args()

    print("=" * 60)
    print("BedJet Pairing Tool")
    print("=" * 60)

    # Check for existing config
    existing = load_config()
    if existing:
        print(f"\nExisting configuration found:")
        print(f"  Pairing Code 1: 0x{existing['pairing_code_1']:02X}")
        print(f"  Pairing Code 2: 0x{existing['pairing_code_2']:02X}")

        response = input("\nOverwrite with new pairing? [y/N]: ").strip().lower()
        if response != 'y':
            print("Keeping existing configuration.")
            return 0

    pair1 = args.pair1
    pair2 = args.pair2

    print(f"""
PAIRING INSTRUCTIONS:
=====================
1. Unplug your BedJet from the wall for 10-30 seconds
2. Press ENTER when ready to start pairing
3. Immediately plug in the BedJet and turn it ON
4. Wait for the BedJet to beep (confirming pairing)

Pairing codes to be used: 0x{pair1:02X}, 0x{pair2:02X}
""")

    input("Press ENTER to start sending pairing signal...")

    if send_pairing_signal(pair1, pair2, args.duration):
        save_config(pair1, pair2)
        print("\n" + "=" * 60)
        print("PAIRING COMPLETE!")
        print("=" * 60)
        print("\nYou can now use bedjet_control.py to send commands.")
        print("Example: python bedjet_control.py cool")
        return 0
    else:
        print("\nPairing failed. Check YardStick One connection.")
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nCancelled")
        sys.exit(1)
    except SystemExit:
        raise
    except:
        # Suppress libusb cleanup crashes on macOS
        sys.exit(0)
