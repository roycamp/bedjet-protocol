#!/usr/bin/env python3
"""
BedJet RF Remote Control

Send commands to BedJet using a YardStick One or compatible transmitter.

Usage:
    python bedjet_control.py <command>

Commands:
    turbo       - Turbo heat mode
    heat        - Normal heat mode
    cool        - Cool mode
    fan_up      - Increase fan speed
    fan_down    - Decrease fan speed
    mute        - Toggle beep mute
    extend      - Extend time

Options:
    --long      - Send as long press (for pairing, etc.)
    --test      - Show packet without sending
    --repeat N  - Number of packet repetitions (default: 5)

Examples:
    python bedjet_control.py cool
    python bedjet_control.py fan_up --repeat 10
    python bedjet_control.py cool --long   # For pairing mode
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

CONFIG_FILE = Path.home() / ".bedjet_433mhz_id"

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

# BedJet RF timing (microseconds)
TIMING = {
    "preamble_off": 4000,   # 4ms OFF before packet
    "preamble_on": 400,     # 400us ON
    "preamble_gap": 600,    # 600us OFF
    "pulse_width": 600,     # ON pulse width
    "gap_0": 400,           # OFF gap for bit 0
    "gap_1": 1200,          # OFF gap for bit 1
    "end_pulse": 600,       # Final pulse after last bit
}

# RF parameters
RF_FREQ_NOMINAL = 433920000  # 433.92 MHz (nominal)
RF_FREQ_ADJUSTED = 433840000  # 433.84 MHz (measured offset)
RF_FREQ = RF_FREQ_NOMINAL    # Start with nominal frequency


def load_config() -> dict:
    """Load pairing codes from config file."""
    if not CONFIG_FILE.exists():
        print(f"Error: Config file not found: {CONFIG_FILE}")
        print("Run 'python bedjet_pair.py' first to capture your remote's pairing codes.")
        return None

    with open(CONFIG_FILE, 'r') as f:
        config = json.load(f)

    required = ['pairing_code_1', 'pairing_code_2']
    for key in required:
        if key not in config:
            print(f"Error: Config file missing '{key}'")
            return None

    return config


def build_packet(command: int, pair1: int, pair2: int, random_byte: int = None) -> bytes:
    """
    Build a BedJet RF packet.

    Format: [command, pairing1, pairing2, random, checksum]
    """
    if random_byte is None:
        # Generate random byte (must be non-zero)
        random_byte = random.randint(1, 255)

    checksum = (command + pair1 + pair2 + random_byte) & 0xFF

    return bytes([command, pair1, pair2, random_byte, checksum])


def packet_to_bits(packet: bytes) -> list:
    """Convert packet bytes to list of bits (MSB first)."""
    bits = []
    for byte in packet:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    return bits


def bits_to_ook_symbols(bits: list) -> list:
    """
    Convert bits to OOK timing symbols.

    Returns list of (state, duration_us) tuples.
    state: 1 = TX on, 0 = TX off
    """
    symbols = []

    # Preamble
    symbols.append((0, TIMING["preamble_off"]))  # 4ms OFF
    symbols.append((1, TIMING["preamble_on"]))   # 400us ON
    symbols.append((0, TIMING["preamble_gap"]))  # 600us OFF

    # Data bits
    for bit in bits:
        # ON pulse (always 600us)
        symbols.append((1, TIMING["pulse_width"]))
        # OFF gap (400us for 0, 1200us for 1)
        if bit == 0:
            symbols.append((0, TIMING["gap_0"]))
        else:
            symbols.append((0, TIMING["gap_1"]))

    # End pulse
    symbols.append((1, TIMING["end_pulse"]))

    return symbols


def symbols_to_raw_bytes(symbols: list, sample_rate: int = 1000000) -> bytes:
    """
    Convert OOK symbols to raw byte stream for transmission.

    For OOK, we just need a stream of 0x00 (off) and 0xFF (on) bytes
    at the appropriate sample rate.
    """
    us_per_sample = 1e6 / sample_rate
    raw = []

    for state, duration_us in symbols:
        num_samples = int(duration_us / us_per_sample)
        byte_val = 0xFF if state else 0x00
        raw.extend([byte_val] * num_samples)

    return bytes(raw)


class YardStickTransmitter:
    """YardStick One transmitter using rfcat."""

    # Use 10000 baud (100µs per bit) for finer timing control
    # Matches the captured real remote timing more closely
    BAUD_RATE = 10000  # 100us per bit

    def __init__(self, freq_hz: int = RF_FREQ_NOMINAL, invert: bool = False):
        self.device = None
        self.freq_hz = freq_hz
        self.invert = invert

    def open(self) -> bool:
        """Open connection to YardStick One."""
        try:
            from rflib import RfCat, MOD_ASK_OOK

            self.device = RfCat()

            # Configure for 433 MHz OOK
            self.device.setFreq(self.freq_hz)
            self.device.setMdmModulation(MOD_ASK_OOK)
            self.device.setMdmDRate(self.BAUD_RATE)
            self.device.setMdmSyncMode(0)  # No sync word
            self.device.setMaxPower()

            # Critical: disable packet features for raw OOK
            self.device.setEnablePktCRC(False)
            self.device.setEnablePktDataWhitening(False)
            self.device.makePktFLEN(255)

            print(f"YardStick One connected")
            print(f"  Frequency: {self.freq_hz / 1e6:.3f} MHz")
            print(f"  Baud rate: {self.BAUD_RATE} (100us/bit)")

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
            print("Error: Device not open")
            return False

        # Build OOK bit stream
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
        bits.extend([0] * 20)  # Short trailing off

        # Invert if needed (some transmitters have inverted OOK)
        if self.invert:
            bits = [1 - b for b in bits]

        # Convert bits to bytes (MSB first)
        data = []
        for i in range(0, len(bits), 8):
            byte_bits = bits[i:i+8]
            # Pad with zeros if needed
            while len(byte_bits) < 8:
                byte_bits.append(0)
            byte_val = 0
            for j, b in enumerate(byte_bits):
                if b:
                    byte_val |= (1 << (7 - j))
            data.append(byte_val)

        return bytes(data)

    def transmit_symbols(self, symbols: list, repeat: int = 1):
        """Legacy method - not used with new approach."""
        return True


class DummyTransmitter:
    """Dummy transmitter for testing (no actual transmission)."""

    def __init__(self):
        self.packet_count = 0

    def open(self) -> bool:
        print("TEST MODE - No actual transmission")
        return True

    def close(self):
        pass

    def transmit_symbols(self, symbols: list, repeat: int = 1):
        self.packet_count += 1
        print(f"  [{self.packet_count}] ~60ms packet (simulated)")
        return True

    def transmit_packet(self, packet: bytes) -> bool:
        self.packet_count += 1
        print(f"  [{self.packet_count}] {packet.hex()}")
        return True


def send_command(command_name: str, long_press: bool = False, repeat: int = 5, test_mode: bool = False, freq_mhz: float = 433.92, invert: bool = False):
    """Send a command to BedJet."""

    # Load config
    config = load_config()
    if not config:
        return 1

    # Get command code
    if command_name not in COMMANDS:
        print(f"Unknown command: {command_name}")
        print(f"Available commands: {', '.join(COMMANDS.keys())}")
        return 1

    cmd_code = COMMANDS[command_name]
    if long_press:
        cmd_code |= 0x80

    pair1 = config['pairing_code_1']
    pair2 = config['pairing_code_2']

    # Generate random byte for this command (same for all repeats)
    random_byte = random.randint(1, 255)

    # Build packet
    packet = build_packet(cmd_code, pair1, pair2, random_byte)

    print(f"\nCommand: {command_name}" + (" (LONG PRESS)" if long_press else ""))
    print(f"Packet:  {packet.hex()}")
    print(f"         cmd=0x{packet[0]:02X} pair1=0x{packet[1]:02X} pair2=0x{packet[2]:02X} "
          f"rand=0x{packet[3]:02X} chk=0x{packet[4]:02X}")
    print(f"Timing:  ~65ms per packet, 150ms gap")

    # Open transmitter
    freq_hz = int(freq_mhz * 1e6)
    if test_mode:
        tx = DummyTransmitter()
    else:
        tx = YardStickTransmitter(freq_hz=freq_hz, invert=invert)

    if not tx.open():
        return 1

    try:
        print(f"\nTransmitting {repeat} times...")

        for i in range(repeat):
            if not tx.transmit_packet(packet):
                print(f"Failed on repeat {i+1}")
                return 1

            # Gap between packets
            if i < repeat - 1:
                time.sleep(0.15)  # 150ms between packets

        print("Done!")

        # Small delay before cleanup to avoid macOS libusb threading crash
        time.sleep(0.2)
        return 0

    finally:
        tx.close()


def list_commands():
    """List available commands."""
    print("\nAvailable BedJet commands:")
    print("-" * 40)
    for name, code in COMMANDS.items():
        print(f"  {name:12} (0x{code:02X})")
    print()
    print("Use --long for long press (e.g., pairing)")


def main():
    parser = argparse.ArgumentParser(
        description="BedJet RF Remote Control",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    %(prog)s cool           Send 'cool' command
    %(prog)s fan_up         Increase fan speed
    %(prog)s mute           Toggle mute
    %(prog)s cool --long    Send 'cool' with long press (for pairing)
    %(prog)s --list         Show available commands
    %(prog)s cool --test    Show packet without transmitting
        """
    )

    parser.add_argument(
        "command",
        nargs="?",
        help="Command to send (turbo, heat, cool, fan_up, fan_down, mute, extend)"
    )
    parser.add_argument(
        "--long", "-l",
        action="store_true",
        help="Send as long press"
    )
    parser.add_argument(
        "--repeat", "-r",
        type=int,
        default=10,
        help="Number of packet repetitions (default: 10)"
    )
    parser.add_argument(
        "--test", "-t",
        action="store_true",
        help="Test mode - show packet without transmitting"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List available commands"
    )
    parser.add_argument(
        "--freq",
        type=float,
        default=433.92,
        help="Frequency in MHz (default: 433.92)"
    )
    parser.add_argument(
        "--invert",
        action="store_true",
        help="Invert OOK signal polarity"
    )

    args = parser.parse_args()

    if args.list:
        list_commands()
        return 0

    if not args.command:
        parser.print_help()
        return 1

    return send_command(
        args.command,
        long_press=args.long,
        repeat=args.repeat,
        test_mode=args.test,
        freq_mhz=args.freq,
        invert=args.invert
    )


if __name__ == "__main__":
    try:
        result = main()
        # Extra delay to help with USB cleanup on macOS
        time.sleep(0.1)
        sys.exit(result)
    except KeyboardInterrupt:
        print("\nCancelled")
        sys.exit(1)
    except SystemExit:
        raise
    except:
        # Suppress libusb cleanup crashes on macOS
        sys.exit(0)
