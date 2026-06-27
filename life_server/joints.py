from dataclasses import asdict, dataclass
from typing import Iterable, List


@dataclass(frozen=True)
class JointDefinition:
    index: int
    key: str
    name: str
    puppet_part: str
    min_value: float
    max_value: float
    home: float = 0.0


JOINTS: List[JointDefinition] = [
    JointDefinition(0, "thumb_mcp", "拇指指根", "麦克风道具", 0, 120, 58),
    JointDefinition(1, "thumb_ip", "拇指指尖", "麦克风道具", 0, 150, 80),
    JointDefinition(2, "thumb_abd", "拇指侧摆", "麦克风道具", 0, 180, 160),
    JointDefinition(3, "thumb_cmc", "拇指旋转", "麦克风道具", 0, 130, 64),
    JointDefinition(4, "index_abd", "食指侧摆", "玩偶左手", -30, 30, -30),
    JointDefinition(5, "index_mcp", "食指指根", "玩偶左手", 0, 180),
    JointDefinition(6, "index_pip", "食指指尖", "玩偶左手", 0, 180),
    JointDefinition(7, "middle_abd", "中指侧摆", "玩偶头部", -30, 30),
    JointDefinition(8, "middle_mcp", "中指指根", "玩偶头部", 0, 180),
    JointDefinition(9, "middle_pip", "中指指尖", "玩偶头部", 0, 180),
    JointDefinition(10, "ring_abd", "无名指侧摆", "玩偶头部", -20, 20),
    JointDefinition(11, "ring_mcp", "无名指指根", "玩偶头部", 0, 180),
    JointDefinition(12, "ring_pip", "无名指指尖", "玩偶头部", 0, 180),
    JointDefinition(13, "pinky_abd", "小指侧摆", "玩偶右手", -20, 20, -20),
    JointDefinition(14, "pinky_mcp", "小指指根", "玩偶右手", 0, 180),
    JointDefinition(15, "pinky_pip", "小指指尖", "玩偶右手", 0, 180),
    JointDefinition(16, "wrist_pitch", "手腕俯仰", "整体节奏", -1000, 1000),
]

JOINT_COUNT = len(JOINTS)
HOME_POSITIONS = [joint.home for joint in JOINTS]
THUMB_MIC_MINIMUMS = [58.0, 80.0, 160.0]
THUMB_MIC_CMC_MAX = 64.0
PUPPET_HAND_CLEARANCE = {
    4: -30.0,
    13: -20.0,
}


def clamp_positions(values: Iterable[float]) -> List[float]:
    positions = [float(value) for value in values]
    if len(positions) != JOINT_COUNT:
        raise ValueError(f"positions must contain {JOINT_COUNT} values")

    clamped: List[float] = []
    for value, joint in zip(positions, JOINTS):
        clamped.append(max(joint.min_value, min(joint.max_value, value)))
    return clamped


def keep_puppet_pose_safe(values: Iterable[float]) -> List[float]:
    positions = clamp_positions(values)
    for index, minimum in enumerate(THUMB_MIC_MINIMUMS):
        positions[index] = max(positions[index], minimum)
    positions[3] = min(positions[3], THUMB_MIC_CMC_MAX)
    for index, value in PUPPET_HAND_CLEARANCE.items():
        positions[index] = value
    return positions


def joints_payload() -> List[dict]:
    return [asdict(joint) for joint in JOINTS]
