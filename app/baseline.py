"""一键校准（任务 A7）：采集至少 30 帧有效原始量取中位数作为个人基线。

接口流程见 docs/api.md 第 2.3 节；基线由四项原始量的中位数组成（RawMetrics）。
"""

from __future__ import annotations

import statistics
import threading
from dataclasses import dataclass

from . import config
from .metrics import BASELINE_KEYS, RawMetrics

INCOMPLETE_FRAME_WARNING = "画面中未检测到完整上半身，本帧未计入"


@dataclass(frozen=True)
class CalibrationStatus:
    """一次 /api/calibrate 调用后的采集状态。"""

    done: bool
    collected: int
    required: int
    ignored: bool = False
    warning: str | None = None
    baseline: dict[str, float] | None = None


class Calibrator:
    """线程安全的校准器：累计有效帧，达到 required 帧后产出中位数基线。"""

    def __init__(self, required: int | None = None) -> None:
        """创建校准器，required 默认取 config.CALIBRATION_FRAMES（30）。"""
        self.required: int = config.CALIBRATION_FRAMES if required is None else required
        self._samples: list[RawMetrics] = []
        self._baseline: RawMetrics | None = None
        self._lock = threading.Lock()

    @property
    def baseline(self) -> RawMetrics | None:
        """当前生效的基线；尚未完成过校准时为 None。"""
        return self._baseline

    def status(self) -> CalibrationStatus:
        """返回当前采集进度（不提交新帧）。"""
        with self._lock:
            return CalibrationStatus(done=False, collected=len(self._samples), required=self.required)

    def reset(self) -> None:
        """清空当前采集进度重新计数；已生效的基线在新基线产生前保持不变。"""
        with self._lock:
            self._samples.clear()

    def submit(self, raw: RawMetrics) -> CalibrationStatus:
        """提交一帧原始量。

        参数:
            raw: 当前帧原始量；四项不全时本帧被忽略（ignored=True 并给出 warning）。
        返回:
            CalibrationStatus；本次累计达到 required 帧时 done=True 且带 baseline 四字段。
        """
        with self._lock:
            if not raw.is_complete():
                return CalibrationStatus(
                    done=False,
                    collected=len(self._samples),
                    required=self.required,
                    ignored=True,
                    warning=INCOMPLETE_FRAME_WARNING,
                )
            self._samples.append(raw)
            if len(self._samples) >= self.required:
                medians: dict[str, float] = {}
                for key in BASELINE_KEYS:
                    values = [float(getattr(sample, key)) for sample in self._samples if getattr(sample, key) is not None]
                    medians[key] = round(float(statistics.median(values)), 4)
                self._baseline = RawMetrics(**medians)
                collected = len(self._samples)
                self._samples.clear()
                return CalibrationStatus(
                    done=True,
                    collected=collected,
                    required=self.required,
                    baseline=medians,
                )
            return CalibrationStatus(done=False, collected=len(self._samples), required=self.required)


_calibrator: Calibrator | None = None
_instance_lock = threading.Lock()


def get_calibrator() -> Calibrator:
    """返回进程内唯一的 Calibrator 单例。"""
    global _calibrator
    with _instance_lock:
        if _calibrator is None:
            _calibrator = Calibrator()
        return _calibrator


def reset_calibrator() -> None:
    """丢弃当前校准器并创建一个全新的（清空基线与采集进度），供测试或重启使用。"""
    global _calibrator
    with _instance_lock:
        _calibrator = Calibrator()
