import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List


class EventBus:
    def __init__(self, max_events: int = 500):
        self._events: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self._seq = 0

    def publish(self, kind: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        with self._lock:
            self._seq += 1
            event = {
                "seq": self._seq,
                "time": time.time(),
                "kind": kind,
                "payload": payload or {},
            }
            self._events.append(event)
            return event

    def since(self, seq: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            return [event for event in self._events if event["seq"] > seq]
