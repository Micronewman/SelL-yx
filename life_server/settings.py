import json
import os
from pathlib import Path
from typing import Any, Dict


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"
SETTINGS_PATH = DATA_DIR / "settings.json"
SKILL_PATH = ROOT / "skill.md"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 18080,
    "driver": "auto",
    "hand_side": "right",
    "default_speed": 60,
    "canfd_device": 0,
    "poll_hardware": False,
    "qwen": {
        "api_key": "",
        "model": "qwen3.5-omni-plus-realtime",
        "realtime_url": "wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
        "sample_rate": 16000,
        "auto_stop_sec": 2.2,
    },
}


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.save(DEFAULT_SETTINGS)

    def load(self) -> Dict[str, Any]:
        try:
            with self.path.open("r", encoding="utf-8") as file:
                settings = json.load(file)
        except Exception:
            settings = {}
        return _merge(DEFAULT_SETTINGS, settings)

    def save(self, data: Dict[str, Any]) -> Dict[str, Any]:
        settings = _merge(DEFAULT_SETTINGS, data)
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(settings, file, ensure_ascii=False, indent=2)
            file.write("\n")
        return settings

    def public(self) -> Dict[str, Any]:
        settings = self.load()
        qwen = dict(settings.get("qwen", {}))
        api_key = qwen.get("api_key") or os.environ.get("DASHSCOPE_API_KEY", "")
        qwen["has_api_key"] = bool(api_key)
        qwen["api_key"] = _mask_key(api_key)
        settings["qwen"] = qwen
        return settings

    def update_public(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        settings = self.load()
        if "qwen" in patch:
            qwen_patch = patch.get("qwen") or {}
            if "api_key" in qwen_patch:
                api_key = str(qwen_patch.get("api_key") or "")
                if "*" not in api_key:
                    settings["qwen"]["api_key"] = api_key.strip()
            for key in ("model", "realtime_url", "sample_rate", "auto_stop_sec"):
                if key in qwen_patch:
                    settings["qwen"][key] = qwen_patch[key]
        for key in ("host", "port", "driver", "hand_side", "default_speed", "canfd_device", "poll_hardware"):
            if key in patch:
                settings[key] = patch[key]
        self.save(settings)
        return self.public()

    def qwen_api_key(self) -> str:
        settings = self.load()
        return os.environ.get("DASHSCOPE_API_KEY") or settings["qwen"].get("api_key", "")


def load_skill_prompt() -> str:
    if SKILL_PATH.exists():
        return SKILL_PATH.read_text(encoding="utf-8")
    return "你是 Linkerhand Life 的 O20 手偶动作导演。只返回 JSON 指令。"


def _merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    result = json.loads(json.dumps(base, ensure_ascii=False))
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def _mask_key(api_key: str) -> str:
    if not api_key:
        return ""
    if len(api_key) <= 8:
        return "*" * len(api_key)
    return f"{api_key[:4]}{'*' * (len(api_key) - 8)}{api_key[-4:]}"
