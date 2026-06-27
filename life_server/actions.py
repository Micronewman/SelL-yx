import copy
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .joints import HOME_POSITIONS, JOINT_COUNT, keep_puppet_pose_safe
from .settings import DATA_DIR


ACTIONS_PATH = DATA_DIR / "actions.json"


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").lower())


def action_identity_from_prompt(prompt: str) -> tuple[str, str]:
    text = re.sub(r"\s+", "", str(prompt or "")).strip()
    text = re.sub(r"[^\w\u4e00-\u9fa5-]", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    if not text:
        text = "custom_action"
    title = text[:14]
    if not title.endswith("动作"):
        title = f"{title}动作"
    return f"{text[:24]}_{int(time.time())}", title


class ActionStore:
    def __init__(self, path: Path = ACTIONS_PATH):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.save_all(default_actions())

    def load_all(self) -> List[Dict[str, Any]]:
        try:
            with self.path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception:
            data = []
        if not isinstance(data, list):
            return default_actions()
        return [normalize_action(action) for action in data if isinstance(action, dict)]

    def save_all(self, actions: Iterable[Dict[str, Any]]) -> None:
        payload = [normalize_action(action) for action in actions]
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
            file.write("\n")

    def list_public(self) -> List[Dict[str, Any]]:
        return self.load_all()

    def get(self, name: str) -> Optional[Dict[str, Any]]:
        for action in self.load_all():
            if action["name"] == name:
                return action
        return None

    def upsert(self, action: Dict[str, Any]) -> Dict[str, Any]:
        normalized = normalize_action(action)
        actions = [item for item in self.load_all() if item["name"] != normalized["name"]]
        actions.append(normalized)
        actions.sort(key=lambda item: (item.get("category", "custom"), item["name"]))
        self.save_all(actions)
        return normalized

    def delete(self, name: str) -> bool:
        name = str(name or "").strip().lower()
        actions = self.load_all()
        target = next((item for item in actions if item["name"] == name), None)
        if not target or target.get("category") == "system":
            return False
        self.save_all(item for item in actions if item["name"] != name)
        return True

    def match_intent(self, text: str) -> Optional[Dict[str, Any]]:
        cleaned = normalize_text(text)
        if not cleaned:
            return None
        best: tuple[int, Dict[str, Any]] | None = None
        for action in self.load_all():
            aliases = [action["name"], action.get("title", ""), *(action.get("aliases") or [])]
            score = 0
            for alias in aliases:
                alias_clean = normalize_text(alias)
                if not alias_clean:
                    continue
                if alias_clean in cleaned or cleaned in alias_clean:
                    score = max(score, len(alias_clean))
            if score and (best is None or score > best[0]):
                best = (score, action)
        return copy.deepcopy(best[1]) if best else None

    def draft_from_prompt(self, prompt: str) -> Dict[str, Any]:
        name, title = action_identity_from_prompt(prompt)
        matched = self.match_intent(prompt)
        if matched:
            draft = copy.deepcopy(matched)
            draft["name"] = name
            draft["title"] = title
            draft["category"] = "draft"
            draft["description"] = f"基于“{matched.get('title', matched['name'])}”生成的草稿"
            return draft

        cleaned = normalize_text(prompt)
        if any(word in cleaned for word in ("唱", "歌", "麦克风", "介绍")):
            return _draft(name, title, "举麦克风并带轻微点头的互动草稿", [
                [20, 35, 128, 70, -8, 32, 20, 0, 20, 8, 0, 18, 8, 8, 28, 18, 80],
                [70, 88, 142, 88, 10, 58, 36, 0, 44, 20, 0, 44, 20, -10, 48, 30, -60],
                [82, 96, 150, 92, -12, 70, 45, 8, 30, 14, -8, 30, 14, 12, 65, 44, 90],
                [62, 84, 138, 80, 12, 54, 32, -6, 42, 18, 6, 42, 18, -12, 50, 34, -40],
            ])
        if any(word in cleaned for word in ("跳", "舞", "节奏", "摇")):
            return _draft(name, title, "左右摆动并带节奏点头的舞蹈草稿", [
                [18, 28, 120, 60, -22, 120, 90, -16, 34, 18, -10, 32, 16, 16, 115, 92, -180],
                [26, 40, 132, 82, 22, 62, 38, 16, 74, 34, 10, 72, 32, -16, 58, 36, 180],
                [18, 28, 120, 60, -18, 115, 88, -14, 38, 18, -8, 36, 16, 14, 112, 90, -160],
                [26, 40, 132, 82, 18, 64, 40, 14, 72, 34, 8, 70, 32, -14, 60, 38, 160],
            ])
        return _draft(name, title, "温柔挥手并轻轻点头的默认草稿", [
            [0, 0, 0, 0, -20, 120, 94, 0, 20, 10, 0, 20, 10, 12, 45, 28, 60],
            [0, 0, 0, 0, 20, 92, 72, 4, 35, 18, -4, 35, 18, -12, 62, 42, -70],
            [0, 0, 0, 0, -18, 120, 94, -4, 24, 12, 4, 24, 12, 12, 48, 30, 60],
            HOME_POSITIONS,
        ])


def normalize_action(action: Dict[str, Any]) -> Dict[str, Any]:
    name = str(action.get("name") or "unnamed").strip().lower().replace(" ", "_")
    frames = action.get("frames") or []
    normalized_frames = []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        positions = frame.get("positions") or HOME_POSITIONS
        normalized_frames.append({
            "positions": keep_puppet_pose_safe(positions),
            "speed": int(frame.get("speed", action.get("speed", 110))),
            "hold_sec": max(0.04, float(frame.get("hold_sec", 0.22))),
        })
    if not normalized_frames:
        normalized_frames.append({"positions": HOME_POSITIONS, "speed": 110, "hold_sec": 0.2})
    if not _is_home_frame(normalized_frames[0]):
        normalized_frames.insert(0, _home_frame())
    if not _is_home_frame(normalized_frames[-1]):
        normalized_frames.append(_home_frame())
    return {
        "name": name,
        "title": str(action.get("title") or name.replace("_", " ").title()),
        "description": str(action.get("description") or ""),
        "category": str(action.get("category") or "custom"),
        "aliases": list(action.get("aliases") or []),
        "loop": int(action.get("loop", 1)),
        "frames": normalized_frames,
    }


def _home_frame() -> Dict[str, Any]:
    return {"positions": list(HOME_POSITIONS), "speed": 60, "hold_sec": 0.18}


def _is_home_frame(frame: Dict[str, Any]) -> bool:
    positions = frame.get("positions") or []
    if len(positions) != JOINT_COUNT:
        return False
    return all(abs(float(value) - float(home)) < 1e-6 for value, home in zip(positions, HOME_POSITIONS))


def _draft(name: str, title: str, description: str, frames: List[List[float]]) -> Dict[str, Any]:
    return normalize_action({
        "name": name,
        "title": title,
        "description": description,
        "category": "draft",
        "aliases": [],
        "frames": [{"positions": frame, "speed": 118, "hold_sec": 0.22} for frame in frames],
    })


def default_actions() -> List[Dict[str, Any]]:
    def frame(values: List[float], hold: float = 0.22, speed: int = 115) -> Dict[str, Any]:
        if len(values) != JOINT_COUNT:
            raise ValueError("default action frame must have 17 values")
        return {"positions": values, "speed": speed, "hold_sec": hold}

    return [
        normalize_action({
            "name": "wave_left",
            "title": "挥左手",
            "category": "preset",
            "description": "食指控制玩偶左手做两次清晰挥手。",
            "aliases": ["挥手", "打招呼", "hello", "你好", "招手", "挥挥手"],
            "frames": [
                frame([0, 0, 0, 0, -24, 128, 98, 0, 18, 10, 0, 18, 10, 6, 24, 16, 60], 0.16),
                frame([0, 0, 0, 0, 22, 92, 72, 4, 28, 14, -2, 28, 14, -8, 36, 24, -50], 0.18),
                frame([0, 0, 0, 0, -24, 130, 100, -4, 20, 10, 2, 20, 10, 8, 28, 18, 70], 0.18),
                frame(HOME_POSITIONS, 0.18),
            ],
        }),
        normalize_action({
            "name": "wave_right",
            "title": "挥右手",
            "category": "preset",
            "description": "小指控制玩偶右手做轻快挥手。",
            "aliases": ["右手挥手", "挥右手", "右边打招呼"],
            "frames": [
                frame([0, 0, 0, 0, -5, 25, 16, 0, 20, 10, 0, 20, 10, -18, 130, 100, -60], 0.16),
                frame([0, 0, 0, 0, 8, 36, 24, 2, 30, 16, -2, 30, 16, 18, 92, 72, 60], 0.18),
                frame([0, 0, 0, 0, -5, 25, 16, -2, 22, 10, 2, 22, 10, -18, 128, 98, -70], 0.18),
                frame(HOME_POSITIONS, 0.18),
            ],
        }),
        normalize_action({
            "name": "nod",
            "title": "点头",
            "category": "preset",
            "description": "中指和无名指带动头部点两下。",
            "aliases": ["点头", "同意", "可以", "yes"],
            "frames": [
                frame([0, 0, 0, 0, 0, 18, 8, 0, 88, 46, 0, 88, 46, 0, 18, 8, 220], 0.16),
                frame([0, 0, 0, 0, 0, 18, 8, 0, 34, 16, 0, 34, 16, 0, 18, 8, -160], 0.18),
                frame([0, 0, 0, 0, 0, 18, 8, 0, 82, 42, 0, 82, 42, 0, 18, 8, 180], 0.16),
                frame(HOME_POSITIONS, 0.2),
            ],
        }),
        normalize_action({
            "name": "shake_head",
            "title": "摇头",
            "category": "preset",
            "description": "头部左右摆动，表达拒绝或俏皮否定。",
            "aliases": ["摇头", "不要", "不行", "no", "拒绝"],
            "frames": [
                frame([0, 0, 0, 0, -6, 22, 10, -24, 64, 30, -14, 68, 32, 6, 22, 10, -120], 0.18),
                frame([0, 0, 0, 0, 6, 22, 10, 24, 64, 30, 14, 68, 32, -6, 22, 10, 120], 0.18),
                frame([0, 0, 0, 0, -6, 22, 10, -22, 58, 26, -12, 62, 28, 6, 22, 10, -100], 0.18),
                frame(HOME_POSITIONS, 0.18),
            ],
        }),
        normalize_action({
            "name": "raise_microphone",
            "title": "举麦克风",
            "category": "preset",
            "description": "拇指把麦克风道具举到嘴边。",
            "aliases": ["举麦克风", "拿麦", "麦克风", "递麦", "采访"],
            "frames": [
                frame([18, 28, 98, 55, 0, 16, 8, 0, 16, 8, 0, 16, 8, 0, 16, 8, 20], 0.18),
                frame([68, 96, 148, 98, -6, 24, 14, 0, 36, 18, 0, 36, 18, 6, 24, 14, 110], 0.28),
                frame([78, 104, 152, 104, 8, 34, 18, 0, 45, 22, 0, 45, 22, -8, 34, 18, 70], 0.28),
            ],
        }),
        normalize_action({
            "name": "sing",
            "title": "唱歌互动",
            "category": "preset",
            "description": "举麦、点头、左右手应和，适合唱歌开场。",
            "aliases": ["唱歌", "唱一首", "唱", "歌手", "演唱"],
            "frames": [
                frame([72, 98, 150, 98, -16, 54, 32, 0, 54, 26, 0, 54, 26, 14, 50, 30, 110], 0.18),
                frame([80, 110, 158, 108, 18, 78, 50, 8, 72, 36, -8, 72, 36, -18, 72, 46, -90], 0.2),
                frame([76, 104, 152, 102, -18, 72, 46, -8, 48, 24, 8, 48, 24, 18, 78, 50, 100], 0.2),
                frame([82, 112, 160, 112, 12, 60, 36, 0, 86, 44, 0, 86, 44, -12, 60, 36, -80], 0.22),
            ],
        }),
        normalize_action({
            "name": "happy_sway",
            "title": "开心摆动",
            "category": "preset",
            "description": "左右小幅摇摆，带一点雀跃情绪。",
            "aliases": ["开心", "高兴", "可爱", "开心摆动", "卖萌"],
            "frames": [
                frame([12, 24, 100, 48, -18, 72, 48, -10, 54, 26, -8, 54, 26, 18, 72, 48, -160], 0.18),
                frame([20, 32, 118, 64, 18, 72, 48, 10, 54, 26, 8, 54, 26, -18, 72, 48, 160], 0.18),
                frame([12, 24, 100, 48, -16, 84, 58, -8, 58, 30, -6, 58, 30, 16, 84, 58, -140], 0.18),
                frame([20, 32, 118, 64, 16, 72, 48, 8, 54, 26, 6, 54, 26, -16, 72, 48, 140], 0.18),
            ],
        }),
        normalize_action({
            "name": "dance_pulse",
            "title": "节奏舞步",
            "category": "preset",
            "description": "左右手反向摆动，手腕跟节拍跳动。",
            "aliases": ["跳舞", "跳支舞", "舞蹈", "节奏", "dance"],
            "frames": [
                frame([20, 32, 115, 62, -24, 125, 96, -16, 36, 18, -10, 36, 18, 16, 118, 92, -220], 0.14, 130),
                frame([28, 44, 132, 82, 24, 58, 34, 16, 78, 38, 10, 78, 38, -16, 56, 34, 220], 0.14, 130),
                frame([18, 30, 112, 58, -20, 112, 86, -12, 42, 20, -8, 42, 20, 14, 108, 84, -180], 0.14, 130),
                frame([30, 46, 136, 84, 20, 64, 40, 12, 72, 34, 8, 72, 34, -14, 64, 40, 180], 0.14, 130),
            ],
        }),
        normalize_action({
            "name": "thinking_tilt",
            "title": "思考歪头",
            "category": "preset",
            "description": "头部微微偏转，像在认真听。",
            "aliases": ["思考", "想一想", "听我说", "认真听", "歪头"],
            "frames": [
                frame([8, 12, 80, 36, -8, 30, 18, -20, 64, 30, -14, 58, 26, 8, 30, 18, -90], 0.26),
                frame([12, 18, 92, 42, -4, 24, 12, -24, 72, 34, -16, 68, 32, 6, 24, 12, -130], 0.36),
                frame(HOME_POSITIONS, 0.24),
            ],
        }),
        normalize_action({
            "name": "listening_pose",
            "title": "倾听",
            "category": "preset",
            "description": "安静抬头等待用户继续说话。",
            "aliases": ["听着", "等待", "准备好了", "继续"],
            "frames": [
                frame([6, 10, 72, 30, -8, 28, 16, 0, 34, 18, 0, 34, 18, 8, 28, 16, 40], 0.26),
                frame([8, 12, 76, 34, -6, 24, 12, 0, 42, 20, 0, 42, 20, 6, 24, 12, 70], 0.32),
            ],
        }),
        normalize_action({
            "name": "cute_greeting",
            "title": "可爱问候",
            "category": "preset",
            "description": "挥手、点头、轻微摆动组合。",
            "aliases": ["可爱打招呼", "问候", "见面", "你好呀"],
            "frames": [
                frame([12, 20, 90, 42, -22, 118, 88, 0, 34, 16, 0, 34, 16, 12, 48, 30, 80], 0.16),
                frame([18, 28, 112, 58, 20, 82, 60, 4, 62, 30, -4, 62, 30, -12, 62, 40, -70], 0.18),
                frame([12, 20, 90, 42, -20, 118, 88, -4, 36, 18, 4, 36, 18, 12, 48, 30, 90], 0.18),
                frame(HOME_POSITIONS, 0.16),
            ],
        }),
        normalize_action({
            "name": "bow",
            "title": "鞠躬谢幕",
            "category": "preset",
            "description": "向前点头并收手，像完成一段表演。",
            "aliases": ["鞠躬", "谢幕", "谢谢", "感谢"],
            "frames": [
                frame([0, 0, 0, 0, 8, 44, 28, 0, 74, 38, 0, 74, 38, -8, 44, 28, 120], 0.22),
                frame([0, 0, 0, 0, 14, 60, 40, 0, 112, 58, 0, 112, 58, -14, 60, 40, 320], 0.32),
                frame(HOME_POSITIONS, 0.22),
            ],
        }),
        normalize_action({
            "name": "celebration",
            "title": "小庆祝",
            "category": "preset",
            "description": "双手抬起左右摆，表达完成任务的兴奋。",
            "aliases": ["庆祝", "成功", "太好了", "棒"],
            "frames": [
                frame([22, 34, 120, 70, -22, 126, 94, -8, 42, 20, 8, 42, 20, 20, 126, 94, -140], 0.16),
                frame([30, 44, 138, 88, 20, 126, 94, 8, 72, 34, -8, 72, 34, -20, 126, 94, 140], 0.16),
                frame([22, 34, 120, 70, -20, 126, 94, -8, 42, 20, 8, 42, 20, 20, 126, 94, -120], 0.16),
                frame(HOME_POSITIONS, 0.18),
            ],
        }),
        normalize_action({
            "name": "reset",
            "title": "回到初始",
            "category": "system",
            "description": "所有关节平滑回到自然初始姿态。",
            "aliases": ["复位", "重置", "停下", "回到初始", "reset"],
            "frames": [frame(HOME_POSITIONS, 0.35, 100)],
        }),
    ]
