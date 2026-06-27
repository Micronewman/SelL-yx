import threading
import time
from typing import Any, Dict, List, Optional

from .events import EventBus
from .hardware import HCanbusAdapter, HardwareUnavailable, SimulationAdapter
from .joints import HOME_POSITIONS, JOINTS, keep_puppet_pose_safe, joints_payload


class UnifiedHandController:
    def __init__(self, settings: Dict[str, Any], events: EventBus):
        self.settings = settings
        self.events = events
        self._lock = threading.RLock()
        self._positions = list(HOME_POSITIONS)
        self._target = list(HOME_POSITIONS)
        self._adapter = SimulationAdapter()
        self._adapter_name = self._adapter.name
        self._hardware_error = ""
        self._action_thread: Optional[threading.Thread] = None
        self._stop_action = threading.Event()
        self._poll_stop = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

    def connect(self) -> None:
        driver = str(self.settings.get("driver", "auto")).lower()
        if driver in ("auto", "hardware"):
            try:
                adapter = HCanbusAdapter(
                    side=str(self.settings.get("hand_side", "right")),
                    canfd_device=int(self.settings.get("canfd_device", 0)),
                )
                adapter.connect()
                adapter.send_positions(HOME_POSITIONS, speed=_safe_speed(self.settings.get("default_speed", 60)))
                self._adapter = adapter
                self._adapter_name = adapter.name
                self._hardware_error = ""
                self.events.publish("device", {"mode": "hardware", "message": "O20 hardware connected"})
            except HardwareUnavailable as exc:
                self._hardware_error = str(exc)
                if driver == "hardware":
                    self.events.publish("device", {"mode": "simulation", "message": self._hardware_error})
                self._adapter = SimulationAdapter()
                self._adapter.connect()
                self._adapter_name = self._adapter.name
        else:
            self._adapter = SimulationAdapter()
            self._adapter.connect()
            self._adapter_name = self._adapter.name

        if self.settings.get("poll_hardware", False):
            self._poll_stop.clear()
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._poll_thread.start()

    def close(self) -> None:
        self.stop()
        self._poll_stop.set()
        if self._poll_thread:
            self._poll_thread.join(timeout=1)
        self._adapter.close()

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": "hardware" if self._adapter_name != "simulation" else "simulation",
                "driver": self._adapter_name,
                "hardware_error": self._hardware_error,
                "positions": list(self._positions),
                "target": list(self._target),
                "joints": joints_payload(),
            }

    def set_positions(self, positions: List[float], speed: int = 60, duration: float = 0.16) -> None:
        target = keep_puppet_pose_safe(positions)
        self._run_motion(target, speed=_safe_speed(speed), duration=max(0.02, float(duration)))

    def run_action(self, action: Dict[str, Any]) -> None:
        self.stop()
        self._stop_action.clear()
        self._action_thread = threading.Thread(target=self._execute_action, args=(action,), daemon=True)
        self._action_thread.start()

    def stop(self) -> None:
        self._stop_action.set()
        if self._action_thread and self._action_thread.is_alive():
            self._action_thread.join(timeout=0.4)
        self._action_thread = None

    def _execute_action(self, action: Dict[str, Any]) -> None:
        self.events.publish("action.started", {"name": action.get("name"), "title": action.get("title")})
        loop_count = max(1, int(action.get("loop", 1)))
        frames = action.get("frames") or []
        try:
            for _ in range(loop_count):
                for frame in frames:
                    if self._stop_action.is_set():
                        self.events.publish("action.stopped", {"name": action.get("name")})
                        return
                    hold = float(frame.get("hold_sec", 0.2))
                    speed = _safe_speed(frame.get("speed", self.settings.get("default_speed", 60)))
                    self._run_motion(frame["positions"], speed=speed, duration=hold)
            self.events.publish("action.finished", {"name": action.get("name"), "title": action.get("title")})
        except Exception as exc:
            self.events.publish("error", {"message": str(exc)})

    def _run_motion(self, target: List[float], speed: int, duration: float) -> None:
        with self._lock:
            start = list(self._positions)
            self._target = list(target)
        if self._adapter_name != "simulation":
            self._adapter.send_positions(target, speed=speed)
            steps = max(2, int(duration * 50))
            for step in range(1, steps + 1):
                if self._stop_action.is_set():
                    return
                ratio = step / steps
                eased = ratio * ratio * (3 - 2 * ratio)
                current = [a + (b - a) * eased for a, b in zip(start, target)]
                with self._lock:
                    self._positions = current
                self.events.publish("state", {"positions": current})
                time.sleep(duration / steps)
            with self._lock:
                self._positions = list(target)
            return
        steps = max(2, int(duration * 50))
        for step in range(1, steps + 1):
            if self._stop_action.is_set():
                return
            ratio = step / steps
            eased = ratio * ratio * (3 - 2 * ratio)
            current = [a + (b - a) * eased for a, b in zip(start, target)]
            with self._lock:
                self._positions = current
            self._adapter.send_positions(current, speed=speed)
            self.events.publish("state", {"positions": current})
            time.sleep(duration / steps)
        with self._lock:
            self._positions = list(target)

    def _poll_loop(self) -> None:
        while not self._poll_stop.is_set():
            real_positions = self._adapter.read_positions()
            if real_positions is not None:
                with self._lock:
                    self._positions = real_positions
                self.events.publish("state", {"positions": real_positions})
            time.sleep(0.1)


def _safe_speed(value: Any) -> int:
    try:
        speed = int(value)
    except Exception:
        speed = 60
    return max(0, min(60, speed))
