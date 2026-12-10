"""T8FB capture-derived serial decoder -> vJoy, with a tqdm terminal monitor.

The EF EE / 32-byte framing and channel order are inferred from the supplied
capture. This is not an official RadioLink protocol implementation.
"""
from __future__ import annotations

import argparse
import struct
import time

PORT = "COM6"
BAUD = 115200
VJOY_MIN, VJOY_CENTER, VJOY_MAX = 1, 16384, 32768
SIGNAL_TIMEOUT = 0.5

# Keep the CH labels from your measurements, not factory channel numbers.
# Observed packet words -> your CH1, CH2, ..., CH8.
CHANNEL_WORD_INDEX = (1, 2, 3, 4, 5, 6, 7, 0)

# Your switch measurements, preserved exactly.
A_POSITIONS = {"UP": 200, "DOWN": 1800}
B_POSITIONS = {"UP": 200, "MID": 100, "DOWN": 1800}
SWITCH_TOLERANCE = 40

# field, raw minimum, raw center (None for a dial), raw maximum, invert
AXES = {
    8: ("wAxisX",    200,  844, 1620, False),  # Right horizontal -> roll
    1: ("wAxisY",    300, 1088, 1800, False),  # Right vertical -> pitch
    2: ("wAxisZ",    200, 1065, 1800, False),  # Left vertical -> throttle
    3: ("wAxisZRot", 267,  821, 1620, False),  # Left horizontal -> yaw
    5: ("wSlider",   200, None, 1800, False),  # Right dial -> Slider
    7: ("wDial",     200, None, 1800, True),   # Left dial -> Dial
}
ALL_AXIS_FIELDS = (
    "wAxisX", "wAxisY", "wAxisZ", "wAxisXRot", "wAxisYRot",
    "wAxisZRot", "wSlider", "wDial",
)
LABELS = (
    "CH1 Right V -> Y", "CH2 Left V -> Z", "CH3 Left H -> Rz",
    "CH4 Switch B", "CH5 Dial R -> Slider", "CH6 Switch A",
    "CH7 Dial L -> Dial", "CH8 Right H -> X",
)


class T8FBParser:
    """Synchronize to the repeating layout observed in your uploaded log."""
    def __init__(self) -> None:
        self.buffer = bytearray()
        self.frames = 0

    def feed(self, data: bytes) -> list[tuple[int, ...]]:
        self.buffer.extend(data)
        decoded = []
        while True:
            start = self.buffer.find(b"\xef\xee")
            if start < 0:
                # Preserve a possible split marker, not arbitrary old data.
                self.buffer[:] = self.buffer[-1:] if self.buffer[-1:] == b"\xef" else b""
                break
            del self.buffer[:start]
            if len(self.buffer) < 34:
                break
            # Verify the next marker before trusting the current block.
            if self.buffer[32:34] != b"\xef\xee":
                del self.buffer[0]
                continue
            # Two marker bytes + two unknown bytes, then eight big-endian words.
            words = struct.unpack_from(">8H", self.buffer, 4)
            del self.buffer[:32]
            if not all(0 <= value <= 4095 for value in words):
                continue
            decoded.append(tuple(words[i] for i in CHANNEL_WORD_INDEX))
            self.frames += 1
        return decoded


def scale(raw: int, low: int, center: int | None,
          high: int, invert: bool = False) -> int:
    """Use measured endpoints and, for sticks, the measured center."""
    raw = max(low, min(high, raw))
    if center is None:
        fraction = (raw - low) / (high - low)
    elif raw <= center:
        fraction = 0.5 * (raw - low) / (center - low)
    else:
        fraction = 0.5 + 0.5 * (raw - center) / (high - center)
    if invert:
        fraction = 1.0 - fraction
    return round(VJOY_MIN + fraction * (VJOY_MAX - VJOY_MIN))


def switch_state(raw: int, positions: dict[str, int]) -> str:
    closest = min(positions, key=lambda key: abs(raw - positions[key]))
    return closest if abs(raw - positions[closest]) <= SWITCH_TOLERANCE else "UNKNOWN"


def neutral_report() -> dict[str, int]:
    report = {field: VJOY_CENTER for field in ALL_AXIS_FIELDS}
    report["wAxisZ"] = VJOY_MIN  # Throttle low when serial input is lost.
    report["lButtons"] = 0
    return report


def make_report(channels: tuple[int, ...]) -> tuple[dict[str, int], str, str]:
    report = neutral_report()
    for channel, (field, low, center, high, invert) in AXES.items():
        report[field] = scale(channels[channel - 1], low, center, high, invert)
    a = switch_state(channels[5], A_POSITIONS)
    b = switch_state(channels[3], B_POSITIONS)
    report["lButtons"] = int(a == "DOWN") | (int(b == "UP") << 1) | (int(b == "DOWN") << 2)
    return report, a, b


def send_report(joystick, report: dict[str, int]) -> None:
    for field, value in report.items():
        setattr(joystick.data, field, value)
    if not joystick.update():
        raise RuntimeError("vJoy rejected the update. Check Device 1 configuration.")


def main() -> None:
    import serial
    from tqdm import tqdm

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", default=PORT)
    cli.add_argument("--device", type=int, default=1)
    cli.add_argument("--bar-min", type=int, default=0)
    cli.add_argument("--bar-max", type=int, default=7000)
    cli.add_argument("--monitor-only", action="store_true")
    args = cli.parse_args()
    if args.bar_max <= args.bar_min:
        cli.error("--bar-max must be greater than --bar-min")

    ser = joystick = status = None
    bars = []
    error = None
    try:
        if not args.monitor_only:
            import pyvjoy
            joystick = pyvjoy.VJoyDevice(args.device)
            for hat in ("bHats", "bHatsEx1", "bHatsEx2", "bHatsEx3"):
                setattr(joystick.data, hat, -1)
            send_report(joystick, neutral_report())

        ser = serial.Serial(args.port, BAUD, bytesize=8, parity="N",
                            stopbits=1, timeout=0.02)
        print(f"{args.port} @ {BAUD} | Ctrl+C stops | Bar range: {args.bar_min}..{args.bar_max}")
        print("Dials -> Slider/Dial. Rx and Ry stay centered.\n")
        for i, label in enumerate(LABELS):
            bars.append(tqdm(total=args.bar_max - args.bar_min, desc=label,
                             position=i, ascii=True, dynamic_ncols=True,
                             bar_format="{desc:<22} |{bar:22}| {postfix}"))
        status = tqdm(total=0, position=8, bar_format="{desc}", dynamic_ncols=True)

        parser = T8FBParser()
        channels = None
        report = neutral_report()
        a = b = "UNKNOWN"
        received = 0
        last_valid = None
        last_draw = 0.0
        live_output = False

        while True:
            incoming = ser.read(min(ser.in_waiting or 1, 4096))
            received += len(incoming)
            samples = parser.feed(incoming)
            now = time.monotonic()
            if samples:
                channels = samples[-1]
                last_valid = now
                report, a, b = make_report(channels)
                if joystick is not None:
                    send_report(joystick, report)
                live_output = True

            fresh = last_valid is not None and now - last_valid <= SIGNAL_TIMEOUT
            if not fresh and live_output:
                report = neutral_report()
                if joystick is not None:
                    send_report(joystick, report)
                live_output = False

            # Refresh the terminal at 10 Hz, not once per incoming packet.
            if now - last_draw >= 0.1:
                last_draw = now
                for i, bar in enumerate(bars):
                    if channels is None:
                        text = "waiting for a valid frame"
                    else:
                        raw = channels[i]
                        bar.n = max(0, min(args.bar_max - args.bar_min, raw - args.bar_min))
                        if i + 1 in AXES:
                            output = report[AXES[i + 1][0]]
                            text = f"raw={raw:4d} out={output:5d}"
                        else:
                            text = f"raw={raw:4d} state={b if i == 3 else a}"
                    bar.set_postfix_str(text, refresh=False)
                    bar.refresh()
                state = "LIVE" if fresh else ("STALE / THROTTLE LOW" if channels else "WAITING FOR SYNC")
                status.set_description_str(f"{state} | RX={received} bytes | Frames={parser.frames}", refresh=True)

    except KeyboardInterrupt:
        pass
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if joystick is not None:
            try:
                send_report(joystick, neutral_report())
            except Exception as exc:
                error = (error + "; " if error else "") + f"vJoy reset failed: {exc}"
        if ser is not None:
            try:
                ser.close()
            except Exception as exc:
                error = (error + "; " if error else "") + f"Serial close failed: {exc}"
        if status is not None:
            status.close()
        for bar in reversed(bars):
            bar.close()
        print("\n" + (error or "Stopped. Serial port closed."))


if __name__ == "__main__":
    main()
