import argparse
import time
from typing import Iterable, Optional

from life_server.hardware import HCanbusAdapter, HardwareUnavailable
from life_server.joints import HOME_POSITIONS, JOINTS


THUMB_FIELDS = (0, 1, 2, 3)


def fmt(values: Optional[Iterable[float]]) -> str:
    if values is None:
        return "no response"
    items = list(values)
    return "[" + ", ".join(str(int(round(value))) for value in items) + "]"


def print_thumb(label: str, values: Optional[list[float]]) -> None:
    print(f"{label}: {fmt(values)}")
    if values is None:
        return
    for index in THUMB_FIELDS:
        joint = JOINTS[index]
        print(f"  motor {index + 1:02d} {joint.key:10s}: {values[index]:7.1f}")


def read_back(adapter: HCanbusAdapter, label: str, attempts: int = 5) -> Optional[list[float]]:
    for attempt in range(1, attempts + 1):
        values = adapter.read_positions(timeout_ms=200)
        if values is not None:
            print_thumb(label, values)
            return values
        time.sleep(0.1)
    print_thumb(label, None)
    return None


def send_and_read(adapter: HCanbusAdapter, label: str, positions: list[float], speed: int, hold: float) -> None:
    print(f"\nsend {label}: {fmt(positions)}")
    adapter.send_positions(positions, speed=speed)
    time.sleep(hold)
    read_back(adapter, f"read after {label}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Probe O20 thumb command/readback values")
    parser.add_argument("--side", default="right", choices=["right", "left"])
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--speed", type=int, default=40)
    parser.add_argument("--hold", type=float, default=1.0)
    args = parser.parse_args()

    adapter = HCanbusAdapter(side=args.side, canfd_device=args.device)
    try:
        print(f"connecting side={args.side} device={args.device} ...")
        adapter.connect()
        print("connected; SDK-style init has sent zero positions and calibration mode")
        read_back(adapter, "read after connect")

        home = list(HOME_POSITIONS)
        send_and_read(adapter, "all_zero", home, args.speed, args.hold)

        thumb_abd_max = list(HOME_POSITIONS)
        thumb_abd_max[2] = 180
        send_and_read(adapter, "thumb_abd_180_only", thumb_abd_max, args.speed, args.hold)

        thumb_cmc_max = list(HOME_POSITIONS)
        thumb_cmc_max[3] = 130
        send_and_read(adapter, "thumb_cmc_130_only", thumb_cmc_max, args.speed, args.hold)

        send_and_read(adapter, "all_zero_final", home, args.speed, args.hold)
    except HardwareUnavailable as exc:
        print(f"hardware unavailable: {exc}")
    finally:
        adapter.close()
        print("closed")


if __name__ == "__main__":
    main()
