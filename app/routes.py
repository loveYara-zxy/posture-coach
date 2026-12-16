"""Flask 路由（REST 接口）。

第 1 轮：/api/health、/api/detect（仅返回 33 关键点，其余字段占位为 null）。
第 2 轮（任务 A10）补全 /api/calibrate、/api/session/*、/api/stats/today。
接口约定见 docs/api.md。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from . import config
from .pose_engine import decode_base64_image, get_engine

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.get("/health")
def health():
    """健康检查：前端据此判断后端是否在线（成员 B 的"后端断开"异常提示用）。"""
    try:
        get_engine()
        model_ready = True
    except FileNotFoundError:
        model_ready = False
    return jsonify({"ok": True, "model_ready": model_ready})


@api_bp.post("/detect")
def detect():
    """接收一帧 base64 图片，返回 33 个姿态关键点。

    请求体（JSON）:
        {"image": "<base64 或 data URL>", "session_id": "可选"}
    返回（JSON）:
        ok / present / landmarks / image_size，
        以及第 2 轮填充的 metrics、score、status、alert、sit_minutes（当前为 null）。
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "请求体必须是 JSON 对象"}), 400
    image_data = payload.get("image")
    if not isinstance(image_data, str) or not image_data.strip():
        return jsonify({"ok": False, "error": "缺少 image 字段"}), 400
    try:
        bgr = decode_base64_image(image_data)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    try:
        engine = get_engine()
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 503
    result = engine.detect(bgr)
    return jsonify(
        {
            "ok": True,
            "present": result.present,
            "landmarks": result.landmarks,
            "image_size": {"width": result.width, "height": result.height},
            # ---- 以下字段第 2 轮实现，先占位保持结构稳定 ----
            "metric_names": list(config.METRIC_THRESHOLDS.keys()),
            "metrics": None,
            "score": None,
            "status": None,
            "alert": None,
            "sit_minutes": None,
        }
    )
