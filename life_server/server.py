import argparse
import json
import mimetypes
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict
from urllib.parse import parse_qs, unquote, urlparse

from .actions import ActionStore
from .controller import UnifiedHandController
from .events import EventBus
from .joints import joints_payload
from .qwen_realtime import QwenRealtimeManager
from .settings import ROOT, WEB_DIR, SettingsStore


class AppContext:
    def __init__(self):
        self.settings_store = SettingsStore()
        self.events = EventBus()
        self.actions = ActionStore()
        self.controller = UnifiedHandController(self.settings_store.load(), self.events)
        self.qwen = QwenRealtimeManager(
            self.settings_store,
            self.actions,
            self.events,
            self._run_action,
        )
        self.controller.connect()

    def close(self) -> None:
        self.qwen.close_all()
        self.controller.close()

    def _run_action(self, action: Dict[str, Any]) -> None:
        self.controller.run_action(action)


def make_handler(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "LinkerhandLife/0.1"

        def log_message(self, fmt: str, *args) -> None:
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/status":
                self._json({"ok": True, "status": ctx.controller.status(), "settings": ctx.settings_store.public()})
                return
            if parsed.path == "/api/actions":
                self._json({"ok": True, "actions": ctx.actions.list_public()})
                return
            if parsed.path == "/api/joints":
                self._json({"ok": True, "joints": joints_payload()})
                return
            if parsed.path == "/api/config":
                self._json({"ok": True, "settings": ctx.settings_store.public()})
                return
            if parsed.path == "/api/events":
                query = parse_qs(parsed.query)
                after = _int(query.get("after", ["0"])[0], 0)
                self._json({"ok": True, "events": ctx.events.since(after)})
                return
            if parsed.path == "/api/urdf":
                self._json({"ok": True, "urdf": _urdf_summary()})
                return
            if parsed.path == "/api/urdf/model":
                model_path = ROOT / "urdf" / "R20-URDF-right" / "urdf" / "R20V10.6(完整)-jian24.urdf"
                self._json({
                    "ok": True,
                    "model": {
                        "name": "R20V10.6(完整)-jian24",
                        "urdf_path": "urdf/R20-URDF-right/urdf/R20V10.6(完整)-jian24.urdf",
                        "mesh_base": "/assets/urdf/R20-URDF-right/meshes/",
                        "urdf": model_path.read_text(encoding="utf-8"),
                    },
                })
                return
            if parsed.path.startswith("/assets/urdf/"):
                self._asset(parsed.path)
                return
            self._static(parsed.path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            routes: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
                "/api/config": self._post_config,
                "/api/actions/run": self._post_run_action,
                "/api/actions/save": self._post_save_action,
                "/api/actions/delete": self._post_delete_action,
                "/api/actions/draft": self._post_draft_action,
                "/api/joints": self._post_joints,
                "/api/voice/start": self._post_voice_start,
                "/api/voice/chunk": self._post_voice_chunk,
                "/api/voice/stop": self._post_voice_stop,
                "/api/stop": self._post_stop,
            }
            route = routes.get(parsed.path)
            if not route:
                self._json({"ok": False, "message": "not found"}, HTTPStatus.NOT_FOUND)
                return
            try:
                payload = self._read_json()
                self._json(route(payload))
            except Exception as exc:
                self._json({"ok": False, "message": str(exc)}, HTTPStatus.BAD_REQUEST)

        def _post_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            return {"ok": True, "settings": ctx.settings_store.update_public(payload)}

        def _post_run_action(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            name = str(payload.get("name") or "")
            action = ctx.actions.get(name)
            if not action:
                matched = ctx.actions.match_intent(name)
                action = matched
            if not action:
                return {"ok": False, "message": f"action not found: {name}"}
            ctx.controller.run_action(action)
            return {"ok": True, "action": action}

        def _post_save_action(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            action = ctx.actions.upsert(payload.get("action") or payload)
            return {"ok": True, "action": action, "actions": ctx.actions.list_public()}

        def _post_delete_action(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            deleted = ctx.actions.delete(str(payload.get("name") or ""))
            if not deleted:
                return {"ok": False, "message": "action not found or cannot delete system action"}
            return {"ok": True, "actions": ctx.actions.list_public()}

        def _post_draft_action(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            draft = ctx.actions.draft_from_prompt(str(payload.get("prompt") or ""))
            ctx.actions.upsert(draft)
            ctx.events.publish("draft.created", {"name": draft["name"], "title": draft["title"]})
            return {"ok": True, "action": draft, "actions": ctx.actions.list_public()}

        def _post_joints(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            positions = payload.get("positions") or []
            speed = int(payload.get("speed", 110))
            duration = float(payload.get("duration", 0.16))
            threading.Thread(target=ctx.controller.set_positions, args=(positions, speed, duration), daemon=True).start()
            return {"ok": True}

        def _post_voice_start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            return ctx.qwen.start()

        def _post_voice_chunk(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            return ctx.qwen.append_audio(str(payload.get("session_id") or ""), str(payload.get("audio") or ""))

        def _post_voice_stop(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            return ctx.qwen.stop(str(payload.get("session_id") or ""))

        def _post_stop(self, payload: Dict[str, Any]) -> Dict[str, Any]:
            ctx.controller.stop()
            return {"ok": True}

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _json(self, data: Dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _static(self, request_path: str) -> None:
            path = request_path.strip("/")
            if not path:
                path = "index.html"
            full_path = (WEB_DIR / path).resolve()
            if not str(full_path).startswith(str(WEB_DIR.resolve())):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if not full_path.exists() or not full_path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(str(full_path))[0] or "application/octet-stream"
            data = full_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _asset(self, request_path: str) -> None:
            relative = unquote(request_path.removeprefix("/assets/urdf/")).replace("/", "\\")
            full_path = (ROOT / "urdf" / relative).resolve()
            urdf_root = (ROOT / "urdf").resolve()
            if not str(full_path).startswith(str(urdf_root)):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if not full_path.exists() or not full_path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(str(full_path))[0] or "application/octet-stream"
            data = full_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def run_server(host: str | None = None, port: int | None = None) -> None:
    ctx = AppContext()
    settings = ctx.settings_store.load()
    address = (host or settings["host"], int(port or settings["port"]))
    server = ThreadingHTTPServer(address, make_handler(ctx))
    print(f"Linkerhand Life running at http://{address[0]}:{address[1]}")
    try:
        server.serve_forever()
    finally:
        ctx.close()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Linkerhand Life local web service")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()
    run_server(args.host, args.port)


def _int(value: str, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _urdf_summary() -> Dict[str, Any]:
    urdf_root = ROOT / "urdf"
    files = []
    if urdf_root.exists():
        for path in urdf_root.rglob("*"):
            if path.is_file() and path.suffix.lower() in {".urdf", ".stl", ".yaml", ".csv"}:
                files.append(str(path.relative_to(ROOT)))
    return {
        "root": str(urdf_root.relative_to(ROOT)) if urdf_root.exists() else "",
        "files": files[:300],
        "visualizer": "webgl-urdf-stl-o20",
    }
