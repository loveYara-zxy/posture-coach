"""三项体态指标计算（任务 A6），定义见 docs/api.md v1.0 第 3 节。

流程：关键点 -> 原始量（RawMetrics）-> 相对个人基线的偏移量 -> 不良判定。
指标顺序固定为 METRIC_NAMES；阈值与几何下限全部来自 app/config.py。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from . import config

# 指标顺序（也是前端展示顺序），与 docs/api.md 的 metric_names 一致
METRIC_NAMES: tuple[str, ...] = ("head_forward", "torso_lean", "shoulder_tilt")
# 校准基线与原始量的四个字段：头前伸、低头、躯干前倾、高低肩
BASELINE_KEYS: tuple[str, ...] = ("head_forward", "head_drop", "torso_lean", "shoulder_tilt")

# MediaPipe Pose 关键点下标
_NOSE = 0
_LEFT_EAR = 7
_RIGHT_EAR = 8
_LEFT_SHOULDER = 11
_RIGHT_SHOULDER = 12
_LEFT_HIP = 23
_RIGHT_HIP = 24

Landmark = Mapping[str, float]


@dataclass(frozen=True)
class RawMetrics:
    """一帧的原始指标量（未经基线比较）；无法计算的项为 None。"""

    head_forward: float | None = None  # h：|耳中点 x − 肩中点 x| / 肩宽
    head_drop: float | None = None  # v：(肩中点 y − 鼻 y) / 肩宽，低头时变小
    torso_lean: float | None = None  # t：|肩中点 x − 髋中点 x| / 躯干长度
    shoulder_tilt: float | None = None  # s：|左肩 y − 右肩 y| / 肩宽

    def is_complete(self) -> bool:
        """四项原始量是否全部可计算（校准只接受完整帧）。"""
        return all(getattr(self, key) is not None for key in BASELINE_KEYS)


def _visible(landmarks: Sequence[Landmark], indices: Sequence[int]) -> bool:
    """指定关键点的 visibility 是否都不低于阈值。"""
    return all(
        float(landmarks[i].get("visibility", 0.0)) >= config.MIN_LANDMARK_VISIBILITY for i in indices
    )


def _shoulder_width(landmarks: Sequence[Landmark]) -> float:
    """左右肩在 x-y 平面内的欧氏距离（归一化坐标）。"""
    return math.hypot(
        float(landmarks[_RIGHT_SHOULDER]["x"]) - float(landmarks[_LEFT_SHOULDER]["x"]),
        float(landmarks[_RIGHT_SHOULDER]["y"]) - float(landmarks[_LEFT_SHOULDER]["y"]),
    )


def extract_raw_metrics(landmarks: Sequence[Landmark]) -> RawMetrics:
    """从 33 个归一化关键点计算四项原始量；不可计算或不可见的项返回 None。

    参数:
        landmarks: 33 个关键点字典，每个含 x / y / visibility。
    返回:
        RawMetrics；关键点数量不足时全部为 None。
    """
    if len(landmarks) < 33:
        return RawMetrics()

    # 肩宽（头前伸、高低肩共用）
    shoulder_ok = _visible(landmarks, (_LEFT_SHOULDER, _RIGHT_SHOULDER))
    width = _shoulder_width(landmarks) if shoulder_ok else 0.0
    width_ok = shoulder_ok and width >= config.MIN_SHOULDER_WIDTH

    head_h: float | None = None
    head_v: float | None = None
    if width_ok and _visible(landmarks, (_NOSE, _LEFT_EAR, _RIGHT_EAR)):
        ear_mid_x = (float(landmarks[_LEFT_EAR]["x"]) + float(landmarks[_RIGHT_EAR]["x"])) / 2.0
        shoulder_mid_x = (
            float(landmarks[_LEFT_SHOULDER]["x"]) + float(landmarks[_RIGHT_SHOULDER]["x"])
        ) / 2.0
        shoulder_mid_y = (
            float(landmarks[_LEFT_SHOULDER]["y"]) + float(landmarks[_RIGHT_SHOULDER]["y"])
        ) / 2.0
        nose_y = float(landmarks[_NOSE]["y"])
        head_h = abs(ear_mid_x - shoulder_mid_x) / width
        head_v = (shoulder_mid_y - nose_y) / width

    tilt: float | None = None
    if width_ok:
        dy = float(landmarks[_LEFT_SHOULDER]["y"]) - float(landmarks[_RIGHT_SHOULDER]["y"])
        tilt = abs(dy) / width

    lean: float | None = None
    if shoulder_ok and _visible(landmarks, (_LEFT_HIP, _RIGHT_HIP)):
        shoulder_mid_x = (
            float(landmarks[_LEFT_SHOULDER]["x"]) + float(landmarks[_RIGHT_SHOULDER]["x"])
        ) / 2.0
        shoulder_mid_y = (
            float(landmarks[_LEFT_SHOULDER]["y"]) + float(landmarks[_RIGHT_SHOULDER]["y"])
        ) / 2.0
        hip_mid_x = (float(landmarks[_LEFT_HIP]["x"]) + float(landmarks[_RIGHT_HIP]["x"])) / 2.0
        hip_mid_y = (float(landmarks[_LEFT_HIP]["y"]) + float(landmarks[_RIGHT_HIP]["y"])) / 2.0
        torso_length = math.hypot(shoulder_mid_x - hip_mid_x, shoulder_mid_y - hip_mid_y)
        if torso_length >= config.MIN_TORSO_LENGTH:
            lean = abs(shoulder_mid_x - hip_mid_x) / torso_length

    return RawMetrics(head_forward=head_h, head_drop=head_v, torso_lean=lean, shoulder_tilt=tilt)


def _metric_entry(
    value: float | None,
    threshold: float,
    calibrated: bool,
) -> dict[str, float | bool | None]:
    """组装单个指标的返回项；不可校准/不可用时 bad 一律为 False。"""
    if value is None:
        return {"value": None, "threshold": threshold, "bad": False, "available": False}
    rounded = round(value, 4)
    bad = bool(calibrated and rounded > threshold)
    return {"value": rounded, "threshold": threshold, "bad": bad, "available": True}


def evaluate_metrics(
    raw: RawMetrics,
    baseline: RawMetrics | None,
    sensitivity: str = config.DEFAULT_SENSITIVITY,
) -> dict[str, dict[str, float | bool | None]]:
    """按 docs/api.md 第 3 节把原始量转换为各指标的 value / threshold / bad / available。

    参数:
        raw: 当前帧原始量。
        baseline: 个人基线（四项原始量的中位数）；None 表示尚未校准。
        sensitivity: 灵敏度 low / medium / high，非法值按默认 medium 处理。
    返回:
        以 METRIC_NAMES 为键的有序字典。
    """
    factor = config.SENSITIVITY_FACTORS.get(
        sensitivity, config.SENSITIVITY_FACTORS[config.DEFAULT_SENSITIVITY]
    )
    calibrated = baseline is not None

    # ---- 头前伸 / 低头：前伸偏移与低头偏移取较大者 ----
    head_value: float | None = None
    if raw.head_forward is not None and raw.head_drop is not None:
        if calibrated and baseline is not None and baseline.head_forward is not None and baseline.head_drop is not None:
            extend_dev = abs(raw.head_forward - baseline.head_forward)
            drop_dev = max(0.0, baseline.head_drop - raw.head_drop)  # 只有比基线更低才算低头
            head_value = max(extend_dev, drop_dev)
        else:
            head_value = abs(raw.head_forward)  # 未校准：基线按 0 处理，仅用于展示原始值

    # ---- 身体前倾 / 驼背 ----
    lean_value: float | None = None
    if raw.torso_lean is not None:
        if calibrated and baseline is not None and baseline.torso_lean is not None:
            lean_value = abs(raw.torso_lean - baseline.torso_lean)
        else:
            lean_value = abs(raw.torso_lean)

    # ---- 高低肩 ----
    tilt_value: float | None = None
    if raw.shoulder_tilt is not None:
        if calibrated and baseline is not None and baseline.shoulder_tilt is not None:
            tilt_value = abs(raw.shoulder_tilt - baseline.shoulder_tilt)
        else:
            tilt_value = abs(raw.shoulder_tilt)

    values = {"head_forward": head_value, "torso_lean": lean_value, "shoulder_tilt": tilt_value}
    return {
        name: _metric_entry(
            values[name],
            round(config.METRIC_THRESHOLDS[name] * factor, 4),
            calibrated,
        )
        for name in METRIC_NAMES
    }
