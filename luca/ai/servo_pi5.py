#!/usr/bin/env python3
"""Raspberry Pi 5 servo helper using native lgpio (/dev/gpiochip4)."""

import argparse
import time
import lgpio


def angle_to_pulse(angle: float) -> int:
    a = max(0.0, min(180.0, float(angle)))
    return int(round(500 + (a / 180.0) * 2000))


def move_servo(pin: int, pulses: list, hold_s: float = 0.65) -> None:
    h = lgpio.gpiochip_open(4)
    try:
        lgpio.gpio_claim_output(h, pin)
        for p in pulses:
            lgpio.tx_servo(h, pin, int(p), 50)
            print(f"GPIO {pin}: pulse={int(p)}us")
            time.sleep(hold_s)
        lgpio.tx_servo(h, pin, 0)
    finally:
        lgpio.gpiochip_close(h)


def main() -> None:
    ap = argparse.ArgumentParser(description="Control a servo on Raspberry Pi 5 via lgpio.")
    ap.add_argument("--pin", type=int, default=18, help="BCM GPIO pin number (default: 18)")
    ap.add_argument("--angle", type=float, default=None, help="Target angle 0..180")
    ap.add_argument("--pulse", type=int, default=None, help="Raw pulse width in us (500..2500)")
    ap.add_argument("--hold", type=float, default=0.65, help="Hold duration per step in seconds")
    ap.add_argument("--sweep", action="store_true", help="Sweep 0 -> 90 -> 180 -> 90 degrees")
    args = ap.parse_args()

    if args.sweep:
        pulses = [angle_to_pulse(a) for a in (0, 90, 180, 90)]
    elif args.pulse is not None:
        pulses = [max(500, min(2500, args.pulse))]
    elif args.angle is not None:
        pulses = [angle_to_pulse(args.angle)]
    else:
        pulses = [angle_to_pulse(90)]

    move_servo(args.pin, pulses, hold_s=args.hold)


if __name__ == "__main__":
    main()