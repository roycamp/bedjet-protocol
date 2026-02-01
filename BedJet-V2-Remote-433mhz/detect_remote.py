#!/usr/bin/env python3
"""
Detect BedJet remote pairing codes using RTL-SDR.
Press any button on your remote to capture its pairing codes.
"""

import json
import subprocess
import sys
import re
import time
from pathlib import Path

FREQUENCY = 433920000
CONFIG_FILE = Path.home() / ".bedjet_433mhz_id"


def save_config(pairing_code_1: int, pairing_code_2: int):
    """Save pairing codes to config file."""
    config = {
        "pairing_code_1": pairing_code_1,
        "pairing_code_2": pairing_code_2,
        "frequency_hz": FREQUENCY,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)
    print(f"\nConfiguration saved to: {CONFIG_FILE}")

def decode_bedjet_bits(bit_string):
    """
    Decode BedJet packet from a bit string.
    """
    # Remove spaces and convert to list of ints
    bits = [int(b) for b in bit_string.replace(' ', '') if b in '01']

    if len(bits) < 40:
        return None

    # Convert bits to bytes (first 40 bits = 5 bytes)
    packet = []
    for i in range(0, 40, 8):
        byte_val = 0
        for j in range(8):
            if i + j < len(bits):
                byte_val = (byte_val << 1) | bits[i + j]
        packet.append(byte_val)

    if len(packet) < 5:
        return None

    cmd, pair1, pair2, rand, chksum = packet[:5]

    # Verify checksum
    calc_chksum = (cmd + pair1 + pair2 + rand) & 0xFF
    if calc_chksum != chksum:
        # Try inverted bits
        inv_bits = [1 - b for b in bits[:40]]
        packet = []
        for i in range(0, 40, 8):
            byte_val = 0
            for j in range(8):
                byte_val = (byte_val << 1) | inv_bits[i + j]
            packet.append(byte_val)
        cmd, pair1, pair2, rand, chksum = packet[:5]
        calc_chksum = (cmd + pair1 + pair2 + rand) & 0xFF
        if calc_chksum != chksum:
            return None

    # Verify pairing codes are non-zero
    if pair1 == 0 or pair2 == 0:
        return None

    # Verify command is valid (1-7, with or without long press flag)
    cmd_base = cmd & 0x7F
    if cmd_base < 1 or cmd_base > 7:
        return None

    commands = {
        0x01: "Turbo heat", 0x02: "Normal heat", 0x03: "Cool",
        0x04: "Fan speed up", 0x05: "Fan speed down",
        0x06: "Mute beep", 0x07: "Extend time"
    }

    long_press = (cmd & 0x80) != 0
    cmd_name = commands.get(cmd_base, f"Unknown")
    if long_press:
        cmd_name += " (long)"

    return {
        "command": cmd,
        "command_name": cmd_name,
        "pairing_code_1": pair1,
        "pairing_code_2": pair2,
        "random": rand,
        "checksum": chksum,
        "raw_hex": bytes(packet).hex(),
        "long_press": long_press
    }


def parse_flex_output(line):
    """
    Parse rtl_433 flex decoder output.
    Look for hex data patterns.
    """
    packets = []

    # Look for codes output like: codes : {40}034b1e5fc3
    codes_match = re.search(r'codes\s*:\s*\{(\d+)\}([0-9a-fA-F]+)', line)
    if codes_match:
        bit_count = int(codes_match.group(1))
        hex_data = codes_match.group(2)

        if bit_count >= 40 and len(hex_data) >= 10:
            try:
                # Convert hex to bytes
                data = bytes.fromhex(hex_data[:10])
                cmd, pair1, pair2, rand, chksum = data[:5]

                # Verify checksum
                calc_chksum = (cmd + pair1 + pair2 + rand) & 0xFF
                if calc_chksum == chksum and pair1 != 0 and pair2 != 0:
                    cmd_base = cmd & 0x7F
                    if 1 <= cmd_base <= 7:
                        commands = {
                            0x01: "Turbo heat", 0x02: "Normal heat", 0x03: "Cool",
                            0x04: "Fan speed up", 0x05: "Fan speed down",
                            0x06: "Mute beep", 0x07: "Extend time"
                        }
                        long_press = (cmd & 0x80) != 0
                        cmd_name = commands.get(cmd_base, "Unknown")
                        if long_press:
                            cmd_name += " (long)"

                        packets.append({
                            "command": cmd,
                            "command_name": cmd_name,
                            "pairing_code_1": pair1,
                            "pairing_code_2": pair2,
                            "random": rand,
                            "raw_hex": data.hex()
                        })
            except:
                pass

    return packets


def main():
    print("=" * 60)
    print("BedJet Remote Detection")
    print("=" * 60)
    print(f"\nFrequency: {FREQUENCY / 1e6:.2f} MHz")
    print("\nPress any button on your BedJet remote.")
    print("The script will detect and display the pairing codes.")
    print("\nPress Ctrl+C to stop.\n")
    print("-" * 60)

    detected_codes = {}

    try:
        # Run rtl_433 with flex decoder configured for BedJet
        # BedJet timing: ~568us pulse (constant), 456us gap (bit 0), 1224us gap (bit 1)
        # Use OOK_PPM which decodes based on gap width, not pulse width
        # s=456 (short gap = bit 0), l=1224 (long gap = bit 1), r=4832 (reset/inter-packet)
        process = subprocess.Popen(
            [
                "rtl_433",
                "-f", str(FREQUENCY),
                "-X", "n=BedJet,m=OOK_PPM,s=456,l=1224,r=4832,g=2000,t=150,bits>=40",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )

        packet_count = 0
        for line in process.stdout:
            line = line.strip()

            # Show startup messages
            if "Using device" in line or "sample rate" in line:
                print(f"  [SDR] {line}")
                continue

            # Show any BedJet detection or pulse data
            if "BedJet" in line or "codes" in line or "Pulse" in line or line.startswith("{"):
                print(f"  [RX] {line}")

            # Parse for BedJet packets
            packets = parse_flex_output(line)

            for packet in packets:
                packet_count += 1
                code_key = (packet['pairing_code_1'], packet['pairing_code_2'])

                if code_key not in detected_codes:
                    detected_codes[code_key] = packet
                    print(f"\n{'='*60}")
                    print(f"DETECTED REMOTE!")
                    print(f"{'='*60}")
                    print(f"  Pairing Code 1: 0x{packet['pairing_code_1']:02X} ({packet['pairing_code_1']})")
                    print(f"  Pairing Code 2: 0x{packet['pairing_code_2']:02X} ({packet['pairing_code_2']})")
                    print(f"  Command: {packet['command_name']}")
                    print(f"  Raw packet: {packet['raw_hex']}")
                    print(f"{'='*60}")

                    # Save the first detected remote's codes
                    if len(detected_codes) == 1:
                        save_config(packet['pairing_code_1'], packet['pairing_code_2'])
                        print(f"\nYou can now use bedjet_control.py to send commands.")

                    print(f"\nContinue pressing buttons or Ctrl+C to stop...\n")

                # Show activity
                if packet_count % 10 == 0:
                    sys.stdout.write(f"\r  Packets received: {packet_count}  ")
                    sys.stdout.flush()

    except KeyboardInterrupt:
        print("\n\n" + "=" * 60)
        print("SUMMARY")
        print("=" * 60)
        if detected_codes:
            print(f"\nDetected {len(detected_codes)} unique remote(s):\n")
            for (p1, p2), packet in detected_codes.items():
                print(f"  Pairing Code 1: 0x{p1:02X} ({p1})")
                print(f"  Pairing Code 2: 0x{p2:02X} ({p2})")
                print()
        else:
            print("\nNo valid BedJet signals detected.")
            print("Make sure you're pressing buttons on the remote.")
        print("=" * 60)

    except FileNotFoundError:
        print("Error: rtl_433 not found.")
        print("Install with: brew install rtl_433")
    finally:
        try:
            process.terminate()
        except:
            pass


if __name__ == "__main__":
    main()
