"""不良姿势提醒与久坐计时（任务 A9）。

规则见 docs/api.md v1.0 第 2.2 节：
- 同一指标连续不良达到 ALERT_HOLD_SECONDS（3 秒）触发一次提醒（triggered 仅在触发帧为 True）；
- 指标恢复良好即复位；同一指标两次触发至少间隔 ALERT_COOLDOWN_SECONDS（10 秒）；
- 多个指标同时满足时只提醒权重最高的一项；
- 活动会话持续满 SIT_REMINDER_MINUTES（45 分钟）触发一次久坐提醒。
所有计时基于调用方传入的单调时间（秒），便于测试。
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from . import config
from .metrics import METRIC_NAMES

SIT_REMINDER_MESSAGE: str = "已连续坐 45 分钟，起来动一动吧"


def posture_message(metric: str) -> str:
    """返回某指标的提醒文案，例如 "高低肩：请调整坐姿"。"""
    return f"{config.METRIC_LABELS.get(metric, metric)}：请调整坐姿"


@dataclass(frozen=True)
class TrackerOutput:
    """一帧检测对应的提醒与久坐状态。"""

    alert: dict[str, Any]
    sit_minutes: int
    sit_reminder: dict[str, Any]


class PostureTracker:
    """线程安全的姿态提醒跟踪器（状态按当前会话维护）。"""

    def __init__(
        self,
        hold_seconds: float | None = None,
        cooldown_seconds: float | None = None,
        sit_reminder_minutes: int | None = None,
    ) -> None:
        """创建跟踪器，时间常量默认取自 app/config.py。"""
        self._hold = config.ALERT_HOLD_SECONDS if hold_seconds is None else hold_seconds
        self._cooldown = (
            config.ALERT_COOLDOWN_SECONDS if cooldown_seconds is None else cooldown_seconds
        )
        self._sit_minutes = (
            config.SIT_REMINDER_MINUTES if sit_reminder_minutes is None else sit_reminder_minutes
        )
        self._lock = threading.Lock()
        self._bad_since: dict[str, float | None] = dict.fromkeys(METRIC_NAMES, None)
        self._alert_metric: str | None = None
        self._last_trigger: dict[str, float] = {}
        self._sit_start: float | None = None
        self._sit_reminded: bool = False

    def start_session(self, now: float) -> None:
        """开始新会话：清空提醒计时并从 now 开始久坐计时。"""
        with self._lock:
            self._reset_posture_state()
            self._last_trigger.clear()
            self._sit_start = now
            self._sit_reminded = False

    def end_session(self) -> None:
        """结束会话：清空提醒与久坐状态。"""
        with self._lock:
            self._reset_posture_state()
            self._last_trigger.clear()
            self._sit_start = None
            self._sit_reminded = False

    def _reset_posture_state(self) -> None:
        """重置不良计时与当前提醒状态（调用方需持锁）。"""
        self._bad_since = dict.fromkeys(METRIC_NAMES, None)
        self._alert_metric = None

    def update(self, metrics: Mapping[str, Mapping[str, Any]], now: float) -> TrackerOutput:
        """用当前帧的指标评估结果推进计时，返回本帧的提醒与久坐状态。

        参数:
            metrics: evaluate_metrics 的返回值（每项含 bad 布尔字段）。
            now: 当前单调时间（秒）。
        返回:
            TrackerOutput，含 alert / sit_minutes / sit_reminder。
        """
        with self._lock:
            # 1. 更新各指标连续不良起始时间
            for name in METRIC_NAMES:
                entry = metrics.get(name)
                bad = isinstance(entry, Mapping) and entry.get("bad") is True
                if bad:
                    if self._bad_since.get(name) is None:
                        self._bad_since[name] = now
                else:
                    self._bad_since[name] = None

            # 2. 正在提醒的指标恢复良好则复位
            if self._alert_metric is not None:
                active_entry = metrics.get(self._alert_metric)
                if not (isinstance(active_entry, Mapping) and active_entry.get("bad") is True):
                    self._alert_metric = None

            # 3. 没有处于提醒状态的指标时，找连续不良已满 hold 秒的候选中权重最高者
            triggered = False
            if self._alert_metric is None:
                candidates = [
                    name
                    for name in METRIC_NAMES
                    if self._bad_since.get(name) is not None
                    and now - float(self._bad_since[name]) >= self._hold
                ]
                if candidates:
                    chosen = max(candidates, key=lambda name: config.SCORE_WEIGHTS.get(name, 0))
                    last = self._last_trigger.get(chosen)
                    if last is None or now - last >= self._cooldown:
                        self._alert_metric = chosen
                        self._last_trigger[chosen] = now
                        triggered = True

            if self._alert_metric is not None:
                alert: dict[str, Any] = {
                    "active": True,
                    "triggered": triggered,
                    "metric": self._alert_metric,
                    "message": posture_message(self._alert_metric),
                }
            else:
                alert = {"active": False, "triggered": False, "metric": None, "message": None}

            # 4. 久坐计时（按活动会话的自然持续时间）
            sit_minutes = 0
            sit_triggered = False
            if self._sit_start is not None:
                elapsed = max(0.0, now - self._sit_start)
                sit_minutes = int(elapsed // 60)
                if not self._sit_reminded and elapsed >= self._sit_minutes * 60:
                    self._sit_reminded = True
                    sit_triggered = True
            sit_reminder: dict[str, Any] = {
                "triggered": sit_triggered,
                "message": SIT_REMINDER_MESSAGE if sit_triggered else None,
            }
            return TrackerOutput(alert=alert, sit_minutes=sit_minutes, sit_reminder=sit_reminder)


_tracker: PostureTracker | None = None
_instance_lock = threading.Lock()


def get_tracker() -> PostureTracker:
    """返回进程内唯一的 PostureTracker 单例。"""
    global _tracker
    with _instance_lock:
        if _tracker is None:
            _tracker = PostureTracker()
        return _tracker


def reset_tracker() -> None:
    """丢弃当前跟踪器并创建全新实例，供测试或重启使用。"""
    global _tracker
    with _instance_lock:
        _tracker = PostureTracker()
