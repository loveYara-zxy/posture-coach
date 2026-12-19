"""全局配置：路径、阈值、权重、计时常量。

所有阈值与权重集中在本文件，其它模块不得硬编码数值。
第 1 轮草案取值，第 2 轮用成员 C 的测试视频统一调参后冻结。
"""

from __future__ import annotations

from pathlib import Path

# ---------- 路径 ----------
BASE_DIR: Path = Path(__file__).resolve().parent.parent
MODEL_PATH: Path = BASE_DIR / "models" / "pose_landmarker_lite.task"
DATA_DIR: Path = BASE_DIR / "data"
DB_PATH: Path = DATA_DIR / "posture.db"
WEB_DIR: Path = BASE_DIR / "web"
DEMO_PAGE_PATH: Path = BASE_DIR / "tests" / "detect_demo.html"

# ---------- 服务 ----------
HOST: str = "127.0.0.1"
PORT: int = 5000
MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 单帧图片上限 5 MB

# ---------- 推理 ----------
MIN_POSE_DETECTION_CONFIDENCE: float = 0.5
MIN_POSE_PRESENCE_CONFIDENCE: float = 0.5
# 关键点 visibility 低于该值视为不可信，计算指标时跳过该帧
MIN_LANDMARK_VISIBILITY: float = 0.5

# ---------- 三项体态指标 ----------
# 指标名 -> 判定阈值（相对个人校准基线的绝对偏移量，均为无量纲比值）
#   head_forward  头前伸/低头：|耳中点相对肩中点的水平偏移| / 肩宽
#   torso_lean    身体前倾/驼背：|肩中点相对髋中点的水平偏移| / 躯干长度
#   shoulder_tilt 高低肩：|左肩 y - 右肩 y| / 肩宽
METRIC_THRESHOLDS: dict[str, float] = {
    "head_forward": 0.06,
    "torso_lean": 0.06,
    "shoulder_tilt": 0.04,
}

# 指标中文名（后端提示与前端展示统一用这份文案）
METRIC_LABELS: dict[str, str] = {
    "head_forward": "头前伸/低头",
    "torso_lean": "身体前倾/驼背",
    "shoulder_tilt": "高低肩",
}

# 几何下限：肩宽 / 躯干长度小于该值时对应指标视为不可用（available=false）
MIN_SHOULDER_WIDTH: float = 0.02
MIN_TORSO_LENGTH: float = 0.02

# 灵敏度倍数：/api/detect 请求的 sensitivity 字段，生效阈值 = 基准阈值 × 倍数
SENSITIVITY_FACTORS: dict[str, float] = {
    "low": 1.5,
    "medium": 1.0,
    "high": 0.7,
}
DEFAULT_SENSITIVITY: str = "medium"

# ---------- 评分 ----------
# 100 分起，每个不良项按权重扣分，最低 0 分；权重之和为 100
SCORE_WEIGHTS: dict[str, int] = {
    "head_forward": 40,
    "torso_lean": 35,
    "shoulder_tilt": 25,
}

# ---------- 提醒与计时 ----------
ALERT_HOLD_SECONDS: float = 3.0  # 同一指标连续不良达到该秒数才提醒
ALERT_COOLDOWN_SECONDS: float = 10.0  # 同一次提醒后的冷却时间，避免重复刷屏
SIT_REMINDER_MINUTES: int = 45  # 连续坐姿满该分钟数提示一次

# ---------- 一键校准 ----------
CALIBRATION_FRAMES: int = 30  # 采集中位数所需的最少有效帧数
