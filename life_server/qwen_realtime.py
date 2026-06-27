import base64
import json
import queue
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

from .actions import ActionStore, action_identity_from_prompt
from .events import EventBus
from .settings import load_skill_prompt

try:
    import websocket  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    websocket = None


ActionHandler = Callable[[Dict[str, Any]], None]


class QwenRealtimeManager:
    def __init__(self, settings_store, action_store: ActionStore, events: EventBus, handle_action: ActionHandler):
        self.settings_store = settings_store
        self.action_store = action_store
        self.events = events
        self.handle_action = handle_action
        self._sessions: Dict[str, QwenRealtimeSession] = {}
        self._lock = threading.Lock()

    def start(self) -> Dict[str, Any]:
        api_key = self.settings_store.qwen_api_key()
        if not api_key:
            self.events.publish("voice.fallback", {"message": "Qwen API key is empty"})
            return {"ok": False, "mode": "fallback", "message": "API key is empty"}
        if websocket is None:
            self.events.publish("voice.fallback", {"message": "websocket-client is not installed"})
            return {"ok": False, "mode": "fallback", "message": "websocket-client is not installed"}

        settings = self.settings_store.load()["qwen"]
        session = QwenRealtimeSession(
            api_key=api_key,
            model=settings.get("model", "qwen3.5-omni-plus-realtime"),
            realtime_url=settings.get("realtime_url", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"),
            events=self.events,
            action_store=self.action_store,
            handle_action=self.handle_action,
        )
        session.start()
        with self._lock:
            self._sessions[session.session_id] = session
        return {"ok": True, "mode": "qwen", "session_id": session.session_id}

    def append_audio(self, session_id: str, audio_b64: str) -> Dict[str, Any]:
        session = self._sessions.get(session_id)
        if not session:
            return {"ok": False, "message": "session not found"}
        session.append_audio(audio_b64)
        return {"ok": True}

    def stop(self, session_id: str) -> Dict[str, Any]:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session:
            session.close()
        return {"ok": True}

    def close_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()


class QwenRealtimeSession:
    def __init__(
        self,
        api_key: str,
        model: str,
        realtime_url: str,
        events: EventBus,
        action_store: ActionStore,
        handle_action: ActionHandler,
    ):
        self.session_id = uuid.uuid4().hex
        self.api_key = api_key
        self.model = model
        self.realtime_url = realtime_url
        self.events = events
        self.action_store = action_store
        self.handle_action = handle_action
        self._ws = None
        self._thread: Optional[threading.Thread] = None
        self._send_thread: Optional[threading.Thread] = None
        self._audio_queue: queue.Queue[str] = queue.Queue()
        self._closed = threading.Event()
        self._text_buffer = ""

    def start(self) -> None:
        url = f"{self.realtime_url}?model={self.model}"
        headers = [
            f"Authorization: Bearer {self.api_key}",
            "OpenAI-Beta: realtime=v1",
        ]
        self._ws = websocket.WebSocketApp(
            url,
            header=headers,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        self._thread = threading.Thread(target=self._ws.run_forever, daemon=True)
        self._thread.start()

    def append_audio(self, audio_b64: str) -> None:
        if audio_b64:
            self._audio_queue.put(audio_b64)

    def close(self) -> None:
        self._closed.set()
        try:
            if self._ws:
                self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
                self._ws.send(json.dumps({"type": "response.create", "response": {"modalities": ["text"]}}))
                time.sleep(0.15)
                self._ws.close()
        except Exception:
            pass

    def _on_open(self, ws) -> None:
        instructions = _prompt_with_action_names(load_skill_prompt(), self.action_store)
        ws.send(json.dumps({
            "type": "session.update",
            "session": {
                "modalities": ["text"],
                "instructions": instructions,
                "input_audio_format": "pcm",
                "turn_detection": {
                    "type": "server_vad",
                    "threshold": 0.5,
                    "silence_duration_ms": 900,
                },
            },
        }, ensure_ascii=False))
        self.events.publish("voice.connected", {"session_id": self.session_id})
        self._send_thread = threading.Thread(target=self._send_loop, args=(ws,), daemon=True)
        self._send_thread.start()

    def _send_loop(self, ws) -> None:
        while not self._closed.is_set():
            try:
                audio_b64 = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": audio_b64}))
            except Exception as exc:
                self.events.publish("voice.error", {"message": str(exc)})
                return

    def _on_message(self, ws, message: str) -> None:
        try:
            data = json.loads(message)
        except Exception:
            return
        event_type = data.get("type", "")
        if event_type == "input_audio_buffer.speech_started":
            self.events.publish("voice.speech_started", {"session_id": self.session_id})
        elif event_type == "input_audio_buffer.speech_stopped":
            self.events.publish("voice.speech_stopped", {"session_id": self.session_id})
            try:
                ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
                ws.send(json.dumps({"type": "response.create", "response": {"modalities": ["text"]}}))
            except Exception:
                pass
        elif event_type == "response.text.delta":
            delta = data.get("delta", "")
            self._text_buffer += delta
            self.events.publish("voice.text_delta", {"text": delta})
        elif event_type == "response.text.done":
            text = data.get("text") or self._text_buffer
            self._text_buffer = ""
            self._dispatch_text(text)
        elif event_type == "error":
            message = data.get("error", {}).get("message", json.dumps(data, ensure_ascii=False))
            self.events.publish("voice.error", {"message": message})

    def _dispatch_text(self, text: str) -> None:
        self.events.publish("voice.text_done", {"text": text})
        action = parse_action_text(text, self.action_store)
        if action:
            self.handle_action(action)

    def _on_error(self, ws, error) -> None:
        self.events.publish("voice.error", {"message": str(error)})

    def _on_close(self, ws, close_status_code, close_msg) -> None:
        self._closed.set()
        self.events.publish("voice.closed", {"session_id": self.session_id})


def parse_action_text(text: str, action_store: ActionStore) -> Optional[Dict[str, Any]]:
    parsed = _extract_json(text)
    if isinstance(parsed, dict):
        if "action" in parsed:
            return action_store.get(str(parsed["action"])) or action_store.match_intent(str(parsed["action"]))
        if "frames" in parsed:
            fallback_text = str(parsed.get("title") or parsed.get("description") or "ai_generated_action")
            fallback_name, fallback_title = action_identity_from_prompt(fallback_text)
            return action_store.upsert({
                "name": str(parsed.get("name") or fallback_name),
                "title": str(parsed.get("title") or fallback_title),
                "description": str(parsed.get("description") or "Qwen 生成的动作草稿"),
                "category": "draft",
                "frames": parsed.get("frames") or [],
            })
    matched = action_store.match_intent(text)
    if matched:
        return matched
    return None


def _extract_json(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    candidates = [text]
    if "```" in text:
        stripped = text.replace("```json", "```")
        candidates.extend(part.strip() for part in stripped.split("```") if part.strip())
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            continue
    return None


def _prompt_with_action_names(prompt: str, action_store: ActionStore) -> str:
    actions = action_store.load_all()
    names = [{"name": item["name"], "title": item["title"], "aliases": item.get("aliases", [])} for item in actions]
    return prompt + "\n\n当前本地动作库：\n" + json.dumps(names, ensure_ascii=False, indent=2)


def pcm_bytes_to_b64(pcm: bytes) -> str:
    return base64.b64encode(pcm).decode("ascii")
