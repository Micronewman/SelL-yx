import argparse
import time

from life_server.hardware import HCanbusAdapter, HardwareUnavailable
from life_server.joints import HOME_POSITIONS


OPEN_HAND = list(HOME_POSITIONS)

FIST = [
    65, 95, 125, 80,
    0, 165, 155,
    0, 165, 155,
    0, 165, 155,
    0, 165, 155,
    0,
]

SOFT_FIST = [
    35, 60, 95, 45,
    0, 95, 80,
    0, 95, 80,
    0, 95, 80,
    0, 95, 80,
    0,
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Minimal O20 CANFD hardware test")
    parser.add_argument("--side", default="right", choices=["right", "left"])
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--speed", type=int, default=60)
    parser.add_argument("--hold", type=float, default=1.2)
    parser.add_argument("--soft", action="store_true", help="use softer half-fist target")
    args = parser.parse_args()

    adapter = HCanbusAdapter(side=args.side, canfd_device=args.device)
    try:
        print(f"connecting side={args.side} device={args.device} ...")
        adapter.connect()
        print("connected")

        fist = SOFT_FIST if args.soft else FIST
        sequence = [
            ("open", OPEN_HAND),
            ("fist", fist),
            ("open", OPEN_HAND),
        ]

        for name, positions in sequence:
            print(f"send {name}: {positions}")
            adapter.send_positions(positions, speed=args.speed)
            time.sleep(args.hold)

        print("done")
    except HardwareUnavailable as exc:
        print(f"hardware unavailable: {exc}")
    finally:
        adapter.close()
        print("closed")


if __name__ == "__main__":
    main()
