"""健康评分（任务 A8）：100 分起按权重扣分，最低 0 分。

规则见 docs/api.md 第 4 节；权重来自 app/config.py 的 SCORE_WEIGHTS。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from . import config


def _is_bad(metrics: Mapping[str, Any], name: str) -> bool:
    """判断某项指标是否被标记为不良（缺失或非 True 均按良好处理）。"""
    entry = metrics.get(name)
    return isinstance(entry, Mapping) and entry.get("bad") is True


def compute_score(metrics: Mapping[str, Mapping[str, Any]]) -> int:
    """计算健康评分：score = max(0, 100 − Σ 不良项权重)。

    参数:
        metrics: 三项指标的评估结果，键为指标名，值含 bad 字段。
    返回:
        0–100 的整数评分。
    """
    deduction = sum(weight for name, weight in config.SCORE_WEIGHTS.items() if _is_bad(metrics, name))
    return max(0, 100 - deduction)


def compute_status(metrics: Mapping[str, Mapping[str, Any]]) -> str:
    """计算整体状态：任一指标不良为 "bad"，否则为 "good"。"""
    return "bad" if any(_is_bad(metrics, name) for name in config.SCORE_WEIGHTS) else "good"
