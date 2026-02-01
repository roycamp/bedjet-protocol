#!/usr/bin/env python3
"""
Capture BedJet remote signals using RTL-SDR and rtl_433.
Run this and press/hold buttons on your remote to see the raw packets.
"""

import subprocess
import sys
import signal

FREQUENCY = 433920000

def main():
    print("=" * 60)
    print("BedJet Signal Capture")
    print("=" * 60)
    print(f"\nFrequency: {FREQUENCY / 1e6:.2f} MHz")
    print("\nPress buttons on your BedJet remote to capture signals.")
    print("Try both short press and long press (hold) of COOL button.")
    print("\nPress Ctrl+C to stop.\n")
    print("-" * 60)

    try:
        # Run rtl_433 with verbose output
        process = subprocess.Popen(
            [
                "rtl_433",
                "-f", str(FREQUENCY),
                "-A",  # Pulse analyzer mode
                "-R", "0",  # Disable all decoders, just show raw
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )

        for line in process.stdout:
            # Print everything - we want to see the raw analysis
            print(line, end='')

    except KeyboardInterrupt:
        print("\n\nStopped.")
    except FileNotFoundError:
        print("Error: rtl_433 not found. Install with: brew install rtl_433")
    finally:
        try:
            process.terminate()
        except:
            pass

if __name__ == "__main__":
    main()
